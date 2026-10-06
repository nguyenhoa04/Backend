import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/sessions/data/services/session_cart_realtime_service.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';

import 'session_cart_live_test.dart' show FakeSessionRepository;

class MemoryTokenStorage extends TokenStorage {
  @override
  Future<String?> getAccessToken() async => 'test-jwt';
}

class MemoryBackendStorage extends BackendConfigStorage {
  final String url;
  MemoryBackendStorage(this.url);
  @override
  Future<String> getBaseUrl() async => url;
}

void main() {
  test(
    'Socket pickup/return override precise fallback, reconnect preserves event ownership and UTC ordering',
    () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final sockets = <WebSocket>[];
      final firstPhase = Completer<void>();
      final secondPhase = Completer<void>();
      var connections = 0;
      Map<String, dynamic> cart(
        int quantity,
        String version,
        String timestamp,
      ) => {
        'session_id': 'session-live',
        'snapshot_version': version,
        'total_quantity': quantity,
        'subtotal': quantity * 12000,
        'updated_at': timestamp,
        'items': quantity == 0
            ? []
            : [
                {
                  'sku': 'milo_180ml',
                  'name': 'Milo',
                  'quantity': quantity,
                  'unit_price': 12000,
                  'unit_weight_grams': 190,
                },
              ],
      };
      final listener = server.listen((request) async {
        final attempt = ++connections;
        final socket = await WebSocketTransformer.upgrade(request);
        sockets.add(socket);
        socket.listen((raw) {
          if (jsonDecode(raw.toString())['type'] != 'authenticate') return;
          socket.add(
            jsonEncode({
              'type': 'temp_cart.connected',
              'session_id': 'session-live',
            }),
          );
          if (attempt == 1) {
            socket.add('{malformed');
            socket.add(
              jsonEncode({
                'type': 'temp_cart.updated',
                'data': cart(1, 'bad', 'not-a-date'),
              }),
            );
            socket.add(jsonEncode({'type': 'temp_cart.updated', 'data': null}));
            socket.add(jsonEncode([]));
            socket.add(
              jsonEncode({
                'type': 'temp_cart.snapshot',
                'data': cart(0, 'bootstrap', '2026-10-03T18:07:58.800+07:00'),
              }),
            );
            socket.add(
              jsonEncode({
                'type': 'temp_cart.updated',
                'data': cart(1, 'event:pickup', '2026-10-03T11:07:58'),
              }),
            );
            socket.add(
              jsonEncode({
                'type': 'temp_cart.updated',
                'data': cart(0, 'event:return', '2026-10-03T18:07:59+07:00'),
              }),
            );
          } else {
            socket.add(
              jsonEncode({
                'type': 'temp_cart.snapshot',
                'data': cart(0, 'event:return', '2026-10-03T11:07:59Z'),
              }),
            );
            socket.add(
              jsonEncode({
                'type': 'temp_cart.snapshot',
                'data': cart(1, 'old-fallback', '2026-10-03T18:09:00+07:00'),
              }),
            );
            socket.add(
              jsonEncode({
                'type': 'temp_cart.snapshot',
                'data': cart(1, 'event:old-pickup', '2026-10-03T11:07:58Z'),
              }),
            );
            socket.add(
              jsonEncode({
                'type': 'temp_cart.updated',
                'data': cart(
                  1,
                  'event:pickup-after-reconnect',
                  '2026-10-03T11:08:00Z',
                ),
              }),
            );
          }
        });
      });
      final service = SessionCartRealtimeService(
        tokenStorage: MemoryTokenStorage(),
        backendConfigStorage: MemoryBackendStorage(
          'http://127.0.0.1:${server.port}',
        ),
      );
      final repo = FakeSessionRepository();
      final provider = SessionProvider(repo: repo, realtimeService: service);
      final quantities = <int>[];
      provider.addListener(() {
        quantities.add(provider.liveTempCart!.totalQuantity);
        expect(provider.liveTempCart!.updatedAt.isUtc, isTrue);
        if (quantities.length == 3) firstPhase.complete();
        if (quantities.length == 7) secondPhase.complete();
      });
      final originalDebugPrint = debugPrint;
      final logs = <String>[];
      debugPrint = (String? message, {int? wrapWidth}) {
        if (message != null) logs.add(message);
      };
      try {
        provider.watchTempCartForSession('session-live');
        await firstPhase.future.timeout(const Duration(seconds: 4));
        expect(quantities, [
          0,
          1,
          0,
        ]); // Immediate callbacks; no REST/door-close wait.
        expect(
          logs
              .where((line) => line.startsWith('WS_MESSAGE_PARSE_ERROR'))
              .length,
          4,
        );
        expect(
          logs.any(
            (line) =>
                line.contains('WS_MESSAGE_RECEIVED type=temp_cart.updated'),
          ),
          isTrue,
        );
        expect(
          logs.any(
            (line) => line.contains(
              'WS_CART_APPLIED session=session-live quantity=1',
            ),
          ),
          isTrue,
        );
        expect(
          logs.any(
            (line) => line.contains(
              'WS_CART_APPLIED session=session-live quantity=0',
            ),
          ),
          isTrue,
        );
        await sockets.first.close();
        await secondPhase.future.timeout(const Duration(seconds: 6));
        expect(connections, 2);
        expect(quantities, [
          0,
          1,
          0,
          0,
          0,
          0,
          1,
        ]); // Stale reconnect fallback stays ignored.
        expect(
          logs.any(
            (line) => line.contains('WS_CART_IGNORED reason=older_snapshot'),
          ),
          isTrue,
        );
        expect(
          provider.liveTempCart!.snapshotVersion,
          'event:pickup-after-reconnect',
        );
        expect(repo.reads, 0);
        expect(service.isConnected, isTrue);
        expect(
          logs.any(
            (line) => line.startsWith('WS_CONNECTED session=session-live'),
          ),
          isTrue,
        );
        expect(
          logs.any(
            (line) => line.startsWith('WS_DISCONNECTED session=session-live'),
          ),
          isTrue,
        );
      } finally {
        debugPrint = originalDebugPrint;
        provider.dispose();
        service.stop();
        for (final socket in sockets) {
          await socket.close();
        }
        await listener.cancel();
        await server.close(force: true);
      }
    },
  );
  test(
    'One authenticated socket multiplexes cart and lifecycle messages',
    () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final connected = Completer<WebSocket>();
      final authenticated = Completer<Map<String, dynamic>>();
      var connectionCount = 0;
      final listener = server.listen((request) async {
        connectionCount++;
        expect(request.uri.path, '/api/v1/ws/sessions/session-live/temp-cart');
        final socket = await WebSocketTransformer.upgrade(request);
        connected.complete(socket);
        socket.listen((raw) {
          if (!authenticated.isCompleted) {
            authenticated.complete(jsonDecode(raw.toString()));
          }
        });
      });
      final service = SessionCartRealtimeService(
        tokenStorage: MemoryTokenStorage(),
        backendConfigStorage: MemoryBackendStorage(
          'http://127.0.0.1:${server.port}',
        ),
      );
      final cartDelivered = Completer<int>();
      final statusDelivered = Completer<void>();
      final statuses = <String>[];
      try {
        service.watchSession(
          sessionId: 'session-live',
          onSnapshot: (snapshot) {
            expect(snapshot.latencyTrace['event_id'], 'trace-milo');
            cartDelivered.complete(snapshot.totalQuantity);
          },
          onLifecycle: (snapshot) {
            statuses.add(snapshot.status);
            if (snapshot.status == 'payment_failed') {
              expect(snapshot.failureCode, 'insufficient_balance');
              expect(snapshot.sessionStatus, 'pending_checkout');
            }
            if (statuses.length == 2) statusDelivered.complete();
          },
        );
        final socket = await connected.future.timeout(
          const Duration(seconds: 3),
        );
        expect(await authenticated.future.timeout(const Duration(seconds: 3)), {
          'type': 'authenticate',
          'access_token': 'test-jwt',
          'include_lifecycle': true,
        });
        socket.add(
          jsonEncode({
            'type': 'temp_cart.connected',
            'session_id': 'session-live',
          }),
        );
        socket.add(
          jsonEncode({
            'type': 'temp_cart.updated',
            'trace': {'event_id': 'trace-milo', 'backend_ms': 10},
            'data': {
              'session_id': 'session-live',
              'snapshot_version': 'v1',
              'total_quantity': 1,
              'subtotal': 12000,
              'updated_at': '2026-10-01T00:00:00Z',
              'items': [
                {
                  'sku': 'milo_180ml',
                  'name': 'Milo',
                  'quantity': 1,
                  'unit_price': 12000,
                  'unit_weight_grams': 190,
                },
              ],
            },
          }),
        );
        for (final status in ['payment_failed', 'completed']) {
          socket.add(
            jsonEncode({
              'type': status == 'payment_failed'
                  ? 'session.status.snapshot'
                  : 'session.status',
              'data': {
                'session_id': 'session-live',
                'status': status,
                'session_status': status == 'completed'
                    ? 'completed'
                    : 'pending_checkout',
                'order_id': 'order-live',
                'payment_status': status == 'completed' ? 'paid' : 'unpaid',
                'failure_code': status == 'payment_failed'
                    ? 'insufficient_balance'
                    : null,
                'final_amount': '12000.00',
                'updated_at': '2026-10-01T00:00:01Z',
              },
            }),
          );
        }
        expect(
          await cartDelivered.future.timeout(const Duration(seconds: 3)),
          1,
        );
        await statusDelivered.future.timeout(const Duration(seconds: 3));
        expect(statuses, ['payment_failed', 'completed']);
        expect(service.isConnected, isTrue);
        expect(connectionCount, 1);
      } finally {
        service.stop();
        if (connected.isCompleted) await (await connected.future).close();
        await listener.cancel();
        await server.close(force: true);
      }
    },
  );
}
