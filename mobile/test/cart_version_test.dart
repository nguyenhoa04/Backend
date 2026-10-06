import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/services/session_cart_realtime_service.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';

import 'session_cart_live_test.dart' show FakeSessionRepository, FakeRealtimeService;
import 'session_realtime_transport_test.dart' show MemoryBackendStorage, MemoryTokenStorage;

Map<String, dynamic> cart(int quantity, int version, {String time = '2026-10-03T11:07:58Z'}) => {
  'session_id': 'session-live',
  'snapshot_version': 'event:$version',
  'cart_version': version,
  'total_quantity': quantity,
  'subtotal': quantity * 12000,
  'updated_at': time,
  'items': quantity == 0 ? [] : [{
    'sku': 'milo_180ml', 'name': 'Milo', 'quantity': quantity,
    'unit_price': 12000, 'unit_weight_grams': 190,
  }],
};

void main() {
  test('Versions reject stale and equal packets even at identical timestamps', () async {
    final repo = FakeSessionRepository();
    final realtime = FakeRealtimeService();
    final provider = SessionProvider(repo: repo, realtimeService: realtime);
    try {
      provider.watchTempCartForSession('session-live');
      realtime.handler!(LiveTempCartModel.fromJson(cart(1, 1)));
      realtime.handler!(LiveTempCartModel.fromJson(cart(0, 2)));
      realtime.handler!(LiveTempCartModel.fromJson(cart(1, 1, time: '2026-10-03T12:00:00Z')));
      realtime.handler!(LiveTempCartModel.fromJson(cart(3, 2)));
      expect(provider.liveTempCart!.totalQuantity, 0);
      expect(provider.localCartVersion, 2);
      repo.response = LiveTempCartModel.fromJson(cart(1, 1));
      await provider.loadTempCartForSession('session-live');
      expect(provider.localCartVersion, 2);
      realtime.handler!(LiveTempCartModel.fromJson(cart(1, 3, time: '2026-10-03T10:00:00Z')));
      expect(provider.localCartVersion, 3);
      expect(provider.liveTempCart!.totalQuantity, 1);
    } finally {
      provider.dispose();
    }
  });

  test('Reconnect snapshot restores missed mutation before delayed packets', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final sockets = <WebSocket>[];
    final initial = Completer<void>();
    final restored = Completer<void>();
    var connections = 0;
    final listener = server.listen((request) async {
      final attempt = ++connections;
      final socket = await WebSocketTransformer.upgrade(request);
      sockets.add(socket);
      socket.listen((raw) {
        if (jsonDecode(raw.toString())['type'] != 'authenticate') return;
        socket.add(jsonEncode({'type': 'temp_cart.connected'}));
        socket.add(jsonEncode({'type': 'temp_cart.snapshot', 'data': cart(attempt == 1 ? 1 : 0, attempt == 1 ? 1 : 2)}));
        if (attempt == 2) {
          socket.add(jsonEncode({'type': 'temp_cart.updated', 'cart': cart(1, 1)}));
          socket.add(jsonEncode({'type': 'temp_cart.updated', 'cart': cart(0, 2)}));
        }
      });
    });
    final service = SessionCartRealtimeService(tokenStorage: MemoryTokenStorage(),
        backendConfigStorage: MemoryBackendStorage('http://127.0.0.1:${server.port}'));
    final provider = SessionProvider(repo: FakeSessionRepository(), realtimeService: service);
    provider.addListener(() {
      if (provider.localCartVersion == 1 && !initial.isCompleted) initial.complete();
      if (provider.localCartVersion == 2 && !restored.isCompleted) restored.complete();
    });
    try {
      provider.watchTempCartForSession('session-live');
      await initial.future.timeout(const Duration(seconds: 4));
      await sockets.first.close();
      await restored.future.timeout(const Duration(seconds: 6));
      // Ensure the delayed packets queued after the snapshot are consumed.
      await Future<void>.delayed(const Duration(milliseconds: 100));
      expect(provider.liveTempCart!.totalQuantity, 0);
      expect(provider.localCartVersion, 2);
      expect(connections, 2);
    } finally {
      provider.dispose();
      for (final socket in sockets) { await socket.close(); }
      await listener.cancel();
      await server.close(force: true);
    }
  });
}
