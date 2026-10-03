import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/sessions/data/services/session_cart_realtime_service.dart';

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
