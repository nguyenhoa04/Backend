import 'dart:async';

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
import 'package:smart_vending_app/features/sessions/data/models/session_balance_model.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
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

LiveTempCartModel datedSnapshot(
  int quantity,
  String version,
  String timestamp,
) => LiveTempCartModel.fromJson({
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
            'name': 'Milo hop 180ml',
            'quantity': quantity,
            'unit_price': 12000,
            'unit_weight_grams': 190,
          },
        ],
});

class FakeSessionRepository extends SessionRepository {
  SessionBalanceModel? balanceResponse;
  @override
  Future<SessionBalanceModel> getSessionBalance(String sessionId) async {
    final balance = balanceResponse;
    if (balance == null) {
      throw const ApiException(message: 'No balance', statusCode: 404);
    }
    return balance;
  }

  int reads = 0;
  LiveTempCartModel response = snapshot(0, 0);
  Future<LiveTempCartModel>? pendingResponse;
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
    return pendingResponse ?? response;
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
  SessionBalanceHandler? balanceHandler;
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
    SessionBalanceHandler? onBalance,
  }) {
    watchedSession = sessionId;
    handler = onSnapshot;
    lifecycleHandler = onLifecycle;
    balanceHandler = onBalance;
  }

  @override
  void stop() {
    watchedSession = null;
    handler = null;
    lifecycleHandler = null;
  }
}

void main() {
  testWidgets(
    'Delayed REST response from a previous session cannot replace the live cart',
    (tester) async {
      final pending = Completer<LiveTempCartModel>();
      final repo = FakeSessionRepository()..pendingResponse = pending.future;
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      try {
        provider.watchTempCartForSession('session-live');
        final oldRequest = provider.loadTempCartForSession('session-live');
        provider.watchTempCartForSession('session-new');
        realtime.handler!(
          LiveTempCartModel(
            sessionId: 'session-new',
            snapshotVersion: 'event:current-pickup',
            totalQuantity: 1,
            subtotal: 12000,
            updatedAt: DateTime.utc(2026, 10, 3, 11, 39),
            items: [],
          ),
        );
        pending.complete(
          datedSnapshot(0, 'event:old-session', '2026-10-03T11:40:00Z'),
        );
        await oldRequest;
        expect(provider.liveTempCart!.sessionId, 'session-new');
        expect(provider.liveTempCart!.totalQuantity, 1);
      } finally {
        provider.dispose();
      }
    },
  );

  testWidgets(
    'Authoritative pickup/return immediately render despite fallback timestamp precision',
    (tester) async {
      final repo = FakeSessionRepository();
      repo.response = datedSnapshot(
        0,
        'baseline-fallback',
        '2026-10-03T11:38:59.800Z',
      );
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
      expect(provider.liveTempCart!.totalQuantity, 0);
      realtime.handler!(
        datedSnapshot(1, 'event:confirmed-pickup', '2026-10-03T11:38:59Z'),
      );
      await tester.pump();
      expect(find.text('Milo hop 180ml'), findsOneWidget);
      expect(provider.liveTempCart!.totalQuantity, 1);
      // A delayed telemetry snapshot can carry a later receive-time, but must
      // never erase an event-owned cart once commerce has become authoritative.
      repo.response = datedSnapshot(
        0,
        'delayed-fallback',
        '2026-10-03T11:39:00Z',
      );
      await provider.loadTempCartForSession('session-live');
      await tester.pump();
      expect(find.text('Milo hop 180ml'), findsOneWidget);
      realtime.handler!(
        datedSnapshot(0, 'event:confirmed-return', '2026-10-03T11:38:59Z'),
      );
      await tester.pump();
      expect(find.text('Milo hop 180ml'), findsNothing);
      expect(provider.liveTempCart!.totalQuantity, 0);
      repo.response = datedSnapshot(
        1,
        'stale-stock-fallback',
        '2026-10-03T11:39:01Z',
      );
      await provider.loadTempCartForSession('session-live');
      expect(provider.liveTempCart!.totalQuantity, 0);
      realtime.handler!(
        datedSnapshot(1, 'event:older-pickup', '2026-10-03T11:38:58Z'),
      );
      expect(
        provider.liveTempCart!.totalQuantity,
        0,
      ); // Old event replay still rejected.
      realtime.handler!(
        datedSnapshot(1, 'event:new-pickup', '2026-10-03T11:39:02Z'),
      );
      expect(provider.liveTempCart!.totalQuantity, 1);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  for (final timestamp in [
    '2026-10-03T11:07:58',
    '2026-10-03 11:07:58',
    '2026-10-03T11:07:58Z',
    '2026-10-03T11:07:58+00:00',
    '2026-10-03T18:07:58+07:00',
    '2026-10-03T18:07:58+0700',
    '2026-10-03T18:07:58+07',
  ]) {
    test('Cart timestamp is UTC: $timestamp', () {
      final value = datedSnapshot(1, 'event:pickup', timestamp);
      expect(value.updatedAt.isUtc, isTrue);
      expect(value.updatedAt, DateTime.utc(2026, 10, 3, 11, 7, 58));
    });
  }

  test(
    'Malformed cart timestamps fail visibly instead of getting a fake time',
    () {
      expect(
        () => datedSnapshot(1, 'event:pickup', 'not-a-date'),
        throwsFormatException,
      );
    },
  );

  testWidgets(
    'Legacy UTC pickup and offset return apply immediately, even in the same second',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      try {
        provider.watchTempCartForSession('session-live');
        realtime.handler!(
          datedSnapshot(0, 'bootstrap', '2026-10-03T18:07:57+07:00'),
        );
        realtime.handler!(
          datedSnapshot(1, 'event:pickup', '2026-10-03T11:07:58'),
        );
        expect(provider.liveTempCart!.totalQuantity, 1);
        expect(provider.liveTempCart!.updatedAt.isUtc, isTrue);
        realtime.handler!(
          datedSnapshot(0, 'event:return', '2026-10-03T18:07:58+07:00'),
        );
        expect(provider.liveTempCart!.totalQuantity, 0);
        expect(provider.liveTempCart!.snapshotVersion, 'event:return');
        expect(repo.reads, 0); // Neither door close nor REST is involved.
      } finally {
        provider.dispose();
      }
    },
  );

  testWidgets(
    'Older and equal-time fallback cannot overwrite authoritative event cart',
    (tester) async {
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
        realtime.handler!(
          datedSnapshot(1, 'event:pickup', '2026-10-03T11:07:58Z'),
        );
        repo.response = datedSnapshot(
          0,
          'fallback-old',
          '2026-10-03T18:07:57+07:00',
        );
        await provider.loadTempCartForSession(
          'session-live',
        ); // An in-flight REST fallback.
        expect(provider.liveTempCart!.totalQuantity, 1);
        expect(
          logs.any(
            (line) => line.contains(
              'WS_CART_IGNORED reason=non_authoritative_snapshot',
            ),
          ),
          isTrue,
        );
        repo.response = datedSnapshot(
          0,
          'fallback-equal',
          '2026-10-03T18:07:58+07:00',
        );
        await provider.loadTempCartForSession('session-live');
        expect(provider.liveTempCart!.snapshotVersion, 'event:pickup');
        expect(
          logs.any(
            (line) => line.contains('reason=non_authoritative_snapshot'),
          ),
          isTrue,
        );
        // UTC normalization also correctly compares directly constructed local values.
        final returned = datedSnapshot(
          0,
          'event:return',
          '2026-10-03T11:07:59Z',
        );
        realtime.handler!(
          LiveTempCartModel(
            sessionId: returned.sessionId,
            snapshotVersion: returned.snapshotVersion,
            totalQuantity: 0,
            subtotal: 0,
            updatedAt: returned.updatedAt.toLocal(),
            items: [],
          ),
        );
        expect(provider.liveTempCart!.totalQuantity, 0);
      } finally {
        debugPrint = originalDebugPrint;
        provider.dispose();
      }
    },
  );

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
      expect(
        logs.any(
          (line) =>
              line.contains('WS_CART_APPLIED session=session-live quantity=1'),
        ),
        isTrue,
      );
      final trace = logs.singleWhere(
        (line) => line.startsWith('LATENCY_TRACE'),
      );
      expect(trace, contains('LATENCY_TRACE event=milo-latency'));
      expect(trace, contains('flutter_snapshot_applied_at_unix_ms='));
      expect(trace, contains('websocket_ms='));
      expect(trace, contains('total_ms='));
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
      expect(find.text('2 loại · 3 sản phẩm'), findsOneWidget);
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
      expect(find.text('0 loại · 0 sản phẩm'), findsOneWidget);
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
      expect(
        repo.reads,
        2,
      ); // Periodic authoritative resync remains active with WS.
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
      expect(repo.reads, 4);
      expect(find.text('Milo hop 180ml'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
