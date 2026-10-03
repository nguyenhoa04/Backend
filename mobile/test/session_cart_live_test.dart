import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/open_cabinet_session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/data/repositories/session_repository.dart';
import 'package:smart_vending_app/features/sessions/data/services/session_cart_realtime_service.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/sessions/presentation/screens/session_active_screen.dart';

LiveTempCartModel snapshot(int quantity, int version) =>
    LiveTempCartModel.fromJson({
      'session_id': 'session-live',
      'snapshot_version': 'live-$version',
      'total_quantity': quantity,
      'subtotal': quantity * 12000,
      'updated_at': DateTime.utc(2026, 10, 1, 0, 0, version).toIso8601String(),
      'items': quantity == 0
          ? []
          : [
              {
                'sku': 'milo_180ml',
                'name': 'Milo hop 180ml',
                'quantity': quantity,
                'unit_price': 12000,
                'unit_weight_grams': 190,
              },
            ],
    });

class FakeSessionRepository extends SessionRepository {
  int reads = 0;
  LiveTempCartModel response = snapshot(0, 0);
  int lifecycleReads = 0;
  SessionLifecycleModel lifecycleResponse = SessionLifecycleModel(
    sessionId: 'session-live',
    status: 'shopping',
    sessionStatus: 'shopping',
    finalAmount: 0,
    updatedAt: DateTime.utc(2026),
  );

  FakeSessionRepository()
    : super(
        api: ApiClient(
          tokenStorage: TokenStorage(),
          backendConfigStorage: BackendConfigStorage(),
        ),
      );

  @override
  Future<LiveTempCartModel> getLatestSessionTempCart(String sessionId) async {
    reads++;
    return response;
  }

  @override
  Future<SessionLifecycleModel> getSessionLifecycle(String sessionId) async {
    lifecycleReads++;
    return lifecycleResponse;
  }
}

class FakeRealtimeService extends SessionCartRealtimeService {
  String? watchedSession;
  TempCartSnapshotHandler? handler;
  SessionLifecycleHandler? lifecycleHandler;
  bool connected = true;

  FakeRealtimeService()
    : super(
        tokenStorage: TokenStorage(),
        backendConfigStorage: BackendConfigStorage(),
      );

  @override
  String? get sessionId => watchedSession;
  @override
  bool get isConnected => connected;
  @override
  void watchSession({
    required String sessionId,
    required TempCartSnapshotHandler onSnapshot,
    SessionLifecycleHandler? onLifecycle,
  }) {
    watchedSession = sessionId;
    handler = onSnapshot;
    lifecycleHandler = onLifecycle;
  }

  @override
  void stop() {
    watchedSession = null;
    handler = null;
    lifecycleHandler = null;
  }
}

void main() {
  testWidgets('Applied WS snapshots log end-to-end latency without REST', (
    tester,
  ) async {
    final repo = FakeSessionRepository();
    final realtime = FakeRealtimeService();
    final provider = SessionProvider(repo: repo, realtimeService: realtime);
    final originalDebugPrint = debugPrint;
    final logs = <String>[];
    debugPrint = (String? message, {int? wrapWidth}) {
      if (message != null) logs.add(message);
    };
    try {
      provider.watchTempCartForSession('session-live');
      final current = snapshot(1, 1);
      final now = DateTime.now().millisecondsSinceEpoch;
      realtime.handler!(
        LiveTempCartModel(
          sessionId: current.sessionId,
          snapshotVersion: current.snapshotVersion,
          totalQuantity: current.totalQuantity,
          subtotal: current.subtotal,
          updatedAt: current.updatedAt,
          items: current.items,
          latencyTrace: {
            'event_id': 'milo-latency',
            'fusion_to_backend_ms': 50,
            'backend_ms': 10,
            'websocket_broadcast_at_unix_ms': now - 20,
            'physical_trigger_at_unix_ms': now - 800,
          },
        ),
      );
      expect(provider.liveTempCart!.totalQuantity, 1);
      expect(repo.reads, 0);
      expect(logs.single, contains('LATENCY_TRACE event=milo-latency'));
      expect(logs.single, contains('flutter_snapshot_applied_at_unix_ms='));
      expect(logs.single, contains('websocket_ms='));
      expect(logs.single, contains('total_ms='));
    } finally {
      debugPrint = originalDebugPrint;
      provider.dispose();
    }
  });
  testWidgets(
    'Complete multi-SKU bundle snapshots update and replay without double quantities',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [sessionProvider.overrideWith((ref) => provider)],
          child: MaterialApp(
            home: SessionActiveScreen(
              session: OpenCabinetSessionModel(
                sessionId: 'session-live',
                cabinetId: 'cabinet-1',
                openedAt: DateTime.now(),
                status: 'shopping',
              ),
            ),
          ),
        ),
      );
      await tester.pump();
      final bundle = LiveTempCartModel.fromJson({
        'session_id': 'session-live',
        'snapshot_version': 'bundle-1',
        'total_quantity': 3,
        'subtotal': 36000,
        'updated_at': DateTime.utc(2026, 10, 1, 0, 0, 1).toIso8601String(),
        'items': [
          {
            'sku': 'milo_180ml',
            'name': 'Milo hop 180ml',
            'quantity': 1,
            'unit_price': 12000,
            'unit_weight_grams': 190,
          },
          {
            'sku': 'pepsi_can_330ml',
            'name': 'Pepsi lon 330ml',
            'quantity': 2,
            'unit_price': 12000,
            'unit_weight_grams': 335,
          },
        ],
      });
      realtime.handler!(bundle);
      await tester.pump();
      expect(find.text('Milo hop 180ml'), findsOneWidget);
      expect(find.text('Pepsi lon 330ml'), findsOneWidget);
      expect(provider.liveTempCart!.totalQuantity, 3);
      expect(
        provider.liveTempCart!.subtotal,
        36000,
      ); // Backend-priced snapshot.
      expect(provider.liveTempCart!.items.map((item) => item.quantity), [1, 2]);
      realtime.handler!(bundle);
      await tester.pump();
      expect(provider.liveTempCart!.totalQuantity, 3);
      expect(repo.reads, 1); // No polling or door-close transition required.
      realtime.handler!(snapshot(0, 2));
      await tester.pump();
      expect(find.text('Milo hop 180ml'), findsNothing);
      expect(find.text('Pepsi lon 330ml'), findsNothing);
      expect(provider.liveTempCart!.totalQuantity, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
  testWidgets(
    'Active screen shows WS pickup and return immediately; REST is fallback',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [sessionProvider.overrideWith((ref) => provider)],
          child: MaterialApp(
            home: SessionActiveScreen(
              session: OpenCabinetSessionModel(
                sessionId: 'session-live',
                cabinetId: 'cabinet-1',
                openedAt: DateTime.now(),
                status: 'shopping',
              ),
            ),
          ),
        ),
      );
      await tester.pump();
      expect(repo.reads, 1); // Initial REST bootstrap only.
      expect(find.text('Milo hop 180ml'), findsNothing);
      realtime.handler!(snapshot(1, 1));
      await tester.pump(); // No polling delay or door-close action.
      expect(find.text('Milo hop 180ml'), findsOneWidget);
      expect(provider.liveTempCart!.totalQuantity, 1);
      realtime.handler!(snapshot(1, 1));
      await tester.pump();
      expect(
        provider.liveTempCart!.totalQuantity,
        1,
      ); // Snapshots are not deltas.
      await tester.pump(const Duration(seconds: 15));
      expect(repo.reads, 1); // Healthy WS suppresses periodic REST.
      realtime.handler!(snapshot(0, 2));
      await tester.pump();
      expect(find.text('Milo hop 180ml'), findsNothing);
      expect(provider.liveTempCart!.totalQuantity, 0);
      // An older REST reply cannot restore an already-returned item.
      repo.response = snapshot(1, 1);
      await provider.loadTempCartForSession('session-live');
      await tester.pump();
      expect(provider.liveTempCart!.totalQuantity, 0);
      realtime.connected = false;
      repo.response = snapshot(1, 3);
      await tester.pump(const Duration(seconds: 15));
      await tester.pump();
      expect(repo.reads, 3);
      expect(find.text('Milo hop 180ml'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
