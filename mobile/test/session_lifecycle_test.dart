import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/features/orders/data/repositories/order_repository.dart';
import 'package:smart_vending_app/features/orders/presentation/providers/order_provider.dart';
import 'package:smart_vending_app/features/orders/presentation/screens/order_detail_screen.dart';
import 'package:smart_vending_app/features/sessions/data/models/open_cabinet_session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/sessions/presentation/screens/session_active_screen.dart';

import 'session_cart_live_test.dart'
    show FakeRealtimeService, FakeSessionRepository, snapshot;

SessionLifecycleModel lifecycle(
  String status,
  int sequence, {
  String? paymentStatus,
  int? version,
}) {
  final payment = paymentStatus ?? (status == 'completed' ? 'paid' : 'unpaid');
  final hasOrder = status != 'shopping' && status != 'finalizing';
  final updated = DateTime.utc(2026, 10, 1, 0, 0, sequence).toIso8601String();
  return SessionLifecycleModel.fromJson({
    'session_id': 'session-live',
    'lifecycle_version': version,
    'cart_version': version,
    'wallet_balance': '88000.00',
    'status': status,
    'session_status': status == 'completed'
        ? 'completed'
        : hasOrder
        ? 'pending_checkout'
        : 'shopping',
    'order_id': hasOrder ? 'order-live' : null,
    'payment_status': hasOrder ? payment : null,
    'final_amount': hasOrder ? '12000.00' : '0.00',
    'updated_at': updated,
    'failure_code': status == 'payment_failed' ? 'insufficient_balance' : null,
    'failure_reason': status == 'payment_failed'
        ? 'Insufficient wallet balance.'
        : null,
    'order': !hasOrder
        ? null
        : {
            'id': 'order-live',
            'order_code': 'ORD-LIVE',
            'session_id': 'session-live',
            'user_id': 'user-live',
            'status': payment == 'paid' ? 'completed' : 'confirmed',
            'payment_status': payment,
            'subtotal_amount': '12000.00',
            'discount_amount': '0.00',
            'final_amount': '12000.00',
            'refunded_amount': '0.00',
            'currency': 'VND',
            'items': [],
            'created_at': updated,
            'updated_at': updated,
          },
  });
}

class FakeOrderRepository extends OrderRepository {
  final OrderModel order;
  FakeOrderRepository(this.order)
    : super(
        api: ApiClient(
          tokenStorage: TokenStorage(),
          backendConfigStorage: BackendConfigStorage(),
        ),
      );
  @override
  Future<OrderModel> getOrderById(String id) async => order;
}

Future<GoRouter> mount(
  WidgetTester tester,
  SessionProvider provider,
  OrderProvider orders,
) async {
  final router = GoRouter(
    initialLocation: '/active',
    routes: [
      GoRoute(
        path: '/active',
        builder: (_, _) => SessionActiveScreen(
          session: OpenCabinetSessionModel(
            sessionId: 'session-live',
            cabinetId: 'cabinet-live',
            openedAt: DateTime.now(),
            status: 'shopping',
          ),
        ),
      ),
      GoRoute(
        path: '/orders/:orderId',
        builder: (_, state) =>
            OrderDetailScreen(orderId: state.pathParameters['orderId']!),
      ),
      GoRoute(
        path: '/topup',
        builder: (_, _) => const Scaffold(body: Text('Top-up flow')),
      ),
      GoRoute(
        path: '/sessions',
        builder: (_, _) => const Scaffold(body: Text('Session results')),
      ),
    ],
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authProvider.overrideWith(
          (ref) => AuthProvider(
            authRepo: AuthRepository(
              api: ApiClient(
                tokenStorage: TokenStorage(),
                backendConfigStorage: BackendConfigStorage(),
              ),
            ),
            tokenStorage: TokenStorage(),
          ),
        ),
        sessionProvider.overrideWith((ref) => provider),
        orderProvider.overrideWith((ref) => orders),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pumpAndSettle();
  return router;
}

void main() {
  testWidgets(
    'Versioned checkout processing and review never display paid receipt',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final orders = OrderProvider(
        repo: FakeOrderRepository(lifecycle('completed', 4).order!),
      );
      final router = await mount(tester, provider, orders);
      realtime.lifecycleHandler!(lifecycle('processing', 1, version: 2));
      await tester.pump();
      expect(find.text('Đang xử lý đơn hàng...'), findsOneWidget);
      expect(provider.lifecycle!.walletBalance, 88000);
      realtime.lifecycleHandler!(lifecycle('shopping', 20, version: 1));
      realtime.lifecycleHandler!(lifecycle('completed', 21, version: 2));
      await tester.pump();
      expect(provider.lifecycle!.status, 'processing');
      realtime.lifecycleHandler!(lifecycle('review_required', 0, version: 3));
      await tester.pump();
      expect(find.text('Giao dịch cần được xác minh'), findsOneWidget);
      expect(provider.lifecycle!.isCompleted, isFalse);
      expect(router.routeInformationProvider.value.uri.path, '/active');
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets(
    'Reconnect authoritative lifecycle version replaces state and prevents rollback',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final orders = OrderProvider(
        repo: FakeOrderRepository(lifecycle('completed', 4).order!),
      );
      final router = await mount(tester, provider, orders);
      realtime.lifecycleHandler!(lifecycle('processing', 1, version: 2));
      realtime.connected = false;
      repo.lifecycleResponse = lifecycle('completed', 4, version: 4);
      await provider.loadLifecycleForSession('session-live');
      await tester.pumpAndSettle();
      expect(provider.lifecycle!.isCompleted, isTrue);
      expect(provider.lifecycle!.walletBalance, 88000);
      realtime.lifecycleHandler!(lifecycle('review_required', 25, version: 3));
      await tester.pump();
      expect(provider.lifecycle!.lifecycleVersion, 4);
      expect(
        router.routeInformationProvider.value.uri.path,
        '/orders/order-live',
      );
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets(
    'Lifecycle progress leaves shopping only after paid completion; duplicates navigate once',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final orders = OrderProvider(
        repo: FakeOrderRepository(lifecycle('completed', 4).order!),
      );
      final router = await mount(tester, provider, orders);
      realtime.handler!(snapshot(1, 1));
      await tester.pump();
      expect(find.text('Milo hop 180ml'), findsOneWidget);
      realtime.lifecycleHandler!(lifecycle('finalizing', 1));
      await tester.pump();
      expect(find.text('Đang xử lý đơn hàng...'), findsOneWidget);
      expect(router.routeInformationProvider.value.uri.path, '/active');
      realtime.lifecycleHandler!(lifecycle('pending_checkout', 2));
      await tester.pump();
      expect(router.routeInformationProvider.value.uri.path, '/active');
      realtime.lifecycleHandler!(lifecycle('payment_processing', 3));
      await tester.pump();
      expect(find.text('Đang xử lý thanh toán...'), findsOneWidget);
      expect(router.routeInformationProvider.value.uri.path, '/active');
      realtime.lifecycleHandler!(lifecycle('completed', 4));
      realtime.lifecycleHandler!(lifecycle('completed', 4));
      await tester.pumpAndSettle();
      expect(
        router.routeInformationProvider.value.uri.path,
        '/orders/order-live',
      );
      expect(find.byType(SessionActiveScreen), findsNothing);
      expect(find.byType(OrderDetailScreen), findsOneWidget);
      expect(find.text('ORD-LIVE'), findsWidgets);
      expect(find.text('Đã thanh toán'), findsOneWidget);
      expect(
        orders.selectedOrder!.finalAmount,
        12000,
      ); // Backend amount, never a Flutter calculation.
      expect(repo.lifecycleReads, 1);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets(
    'Insufficient balance stays visible with retry/top-up; completed unpaid cannot navigate',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final orders = OrderProvider(
        repo: FakeOrderRepository(lifecycle('payment_failed', 2).order!),
      );
      final router = await mount(tester, provider, orders);
      realtime.lifecycleHandler!(lifecycle('payment_failed', 2));
      await tester.pump();
      expect(find.text('Thanh toán thất bại'), findsOneWidget);
      expect(
        find.text('Số dư ví không đủ. Vui lòng nạp tiền và thử lại.'),
        findsOneWidget,
      );
      expect(find.text('Xem đơn hàng / Thử thanh toán lại'), findsOneWidget);
      expect(find.text('Nạp tiền vào ví'), findsOneWidget);
      expect(router.routeInformationProvider.value.uri.path, '/active');
      realtime.lifecycleHandler!(
        lifecycle('completed', 3, paymentStatus: 'unpaid'),
      );
      await tester.pump();
      expect(router.routeInformationProvider.value.uri.path, '/active');
      realtime.lifecycleHandler!(lifecycle('payment_failed', 4));
      await tester.pump();
      await tester.tap(find.text('Nạp tiền vào ví'));
      await tester.pumpAndSettle();
      expect(find.text('Top-up flow'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets(
    'Disconnected lifecycle REST fallback recovers completion without overwriting live state',
    (tester) async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final orders = OrderProvider(
        repo: FakeOrderRepository(lifecycle('completed', 4).order!),
      );
      final router = await mount(tester, provider, orders);
      realtime.lifecycleHandler!(lifecycle('payment_processing', 2));
      repo.lifecycleResponse = lifecycle('payment_processing', 2);
      await tester.pump(const Duration(seconds: 15));
      expect(
        repo.lifecycleReads,
        2,
      ); // Connected sockets also receive periodic authoritative resync.
      expect(provider.lifecycle!.status, 'payment_processing');
      realtime.connected = false;
      repo.lifecycleResponse = lifecycle('completed', 4);
      await tester.pump(const Duration(seconds: 15));
      await tester.pumpAndSettle();
      expect(repo.lifecycleReads, 3);
      expect(
        router.routeInformationProvider.value.uri.path,
        '/orders/order-live',
      );
      repo.lifecycleResponse = lifecycle('pending_checkout', 1);
      await provider.loadLifecycleForSession('session-live');
      expect(provider.lifecycle!.isCompleted, isTrue);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );
}
