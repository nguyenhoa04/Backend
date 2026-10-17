import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/app/router/home_screen.dart';
import 'package:smart_vending_app/app/theme/app_theme.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:smart_vending_app/features/orders/data/repositories/order_repository.dart';
import 'package:smart_vending_app/features/orders/presentation/providers/order_provider.dart';
import 'package:smart_vending_app/features/sessions/data/models/cabinet_live_telemetry_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';
import 'package:smart_vending_app/features/wallet/presentation/providers/wallet_provider.dart';

import 'session_balance_test.dart' show balance;
import 'helpers/debt_fakes.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'session_cart_live_test.dart'
    show FakeRealtimeService, FakeSessionRepository;

ApiClient api() => ApiClient(
  tokenStorage: TokenStorage(),
  backendConfigStorage: BackendConfigStorage(),
);

class HomeAuth extends AuthProvider {
  HomeAuth()
    : super(
        authRepo: AuthRepository(api: api()),
        tokenStorage: TokenStorage(),
      );
  @override
  UserModel get user => UserModel(
    id: 'user-live',
    email: 'test@example.com',
    fullName: 'Test User',
    role: 'user',
    status: 'active',
    createdAt: DateTime.now(),
    updatedAt: DateTime.now(),
  );
}

class HomeWallet extends WalletProvider {
  HomeWallet() : super(repo: WalletRepository(api: api()));
  @override
  Future<void> loadWallet(String userId, {bool silent = false}) async {}
}

class HomeOrders extends OrderProvider {
  HomeOrders() : super(repo: OrderRepository(api: api()));
  @override
  Future<bool> loadOrderBySession(String sessionId) async => false;
}

class HomeRepository extends FakeSessionRepository {
  SessionModel? current = session();
  @override
  Future<SessionModel?> getCurrentSession() async => current;
  @override
  Future<CabinetLiveTelemetryModel> getLatestCabinetTelemetry(
    String cabinetId,
  ) async => throw const ApiException(message: 'No telemetry', statusCode: 404);
}

SessionModel session({
  String status = 'shopping',
  String id = 'session-live',
}) => SessionModel(
  id: id,
  sessionCode: 'SESSION-LIVE',
  userId: 'user-live',
  cabinetId: 'cabinet-live',
  cabinetCode: 'CAB-LIVE',
  totalAmount: 60000,
  status: status,
  createdAt: DateTime.now(),
  updatedAt: DateTime.now(),
);

SessionLifecycleModel checkout(
  String status,
  int version, {
  String? paymentStatus,
}) => SessionLifecycleModel(
  sessionId: 'session-live',
  status: status,
  sessionStatus: status == 'completed' ? 'completed' : 'pending_checkout',
  paymentStatus: paymentStatus ?? 'unpaid',
  orderId: 'order-live',
  finalAmount: 60000,
  walletBalance: 10000,
  updatedAt: DateTime.now(),
  lifecycleVersion: version,
);

LiveTempCartModel cart(int version, List<int> quantities) =>
    LiveTempCartModel.fromJson({
      'session_id': 'session-live',
      'snapshot_version': 'event:$version',
      'cart_version': version,
      'total_quantity': quantities.fold<int>(0, (sum, value) => sum + value),
      'subtotal': 60000,
      'updated_at': DateTime.now().toUtc().toIso8601String(),
      'items': [
        for (var i = 0; i < quantities.length; i++)
          if (quantities[i] > 0)
            {
              'sku': ['milo', 'pepsi', 'nabati', 'pocky'][i],
              'name': ['Milo', 'Pepsi', 'Nabati', 'Pocky'][i],
              'quantity': quantities[i],
              'unit_price': 12000,
              'unit_weight_grams': 190,
            },
      ],
    });

Future<GoRouter> mountHome(
  WidgetTester tester,
  SessionProvider provider,
) async {
  final router = GoRouter(
    routes: [
      GoRoute(path: '/', builder: (_, _) => const HomeScreen()),
      GoRoute(
        path: '/topup',
        builder: (_, _) => const Scaffold(body: Text('Top-up flow')),
      ),
      GoRoute(
        path: '/orders/:id',
        builder: (_, _) => const Scaffold(body: Text('Order retry flow')),
      ),
    ],
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authProvider.overrideWith((ref) => HomeAuth()),
        walletProvider.overrideWith((ref) => HomeWallet()),
        orderProvider.overrideWith((ref) => HomeOrders()),
        sessionProvider.overrideWith((ref) => provider),
        debtProvider.overrideWith(
          (ref) => DebtProvider(
            repository: FakeDebtRepository()
              ..response = debtSummaryJson(
                debt: 0,
                wallet: 100000,
                enabled: false,
              ),
          ),
        ),
      ],
      child: MaterialApp.router(theme: AppTheme.light, routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump();
  return router;
}

void main() {
  testWidgets(
    'Home receives balance and cart updates; returns and top-ups clear warning',
    (tester) async {
      tester.view.physicalSize = const Size(320, 1300);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final repo = HomeRepository()..balanceResponse = balance(1, 1);
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final router = await mountHome(tester, provider);
      expect(realtime.watchedSession, 'session-live');
      expect(
        find.text('Additional Top-up Required: 10,000 VND'),
        findsOneWidget,
      );
      expect(find.text('Wallet Balance: 50,000 VND'), findsOneWidget);
      expect(find.text('Cart Total: 60,000 VND'), findsOneWidget);
      realtime.handler!(cart(1, [2, 1, 1, 1]));
      await tester.pump();
      expect(find.text('4 types · 5 items'), findsOneWidget);
      realtime.handler!(cart(2, [1, 1, 1, 0]));
      realtime.balanceHandler!(balance(2, 1, warning: false));
      await tester.pump();
      expect(find.text('3 types · 3 items'), findsOneWidget);
      expect(find.textContaining('Additional Top-up Required'), findsNothing);
      realtime.handler!(cart(3, [2, 1, 1, 1]));
      realtime.balanceHandler!(balance(3, 1));
      await tester.pump();
      realtime.balanceHandler!(balance(3, 2, warning: false));
      await tester.pump();
      expect(find.textContaining('Additional Top-up Required'), findsNothing);
      expect(find.text('4 types · 5 items'), findsOneWidget);
      realtime.handler!(cart(4, [1]));
      await tester.pump();
      expect(find.text('1 type · 1 item'), findsOneWidget);
      realtime.handler!(cart(5, []));
      await tester.pump();
      expect(find.text('0 types · 0 items'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets(
    'Home recovers missed events through REST while connected and disconnected',
    (tester) async {
      final repo = HomeRepository()..balanceResponse = balance(1, 1);
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final router = await mountHome(tester, provider);
      repo.balanceResponse = balance(1, 2, warning: false);
      repo.lifecycleResponse = checkout('review_required', 2);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
      expect(find.textContaining('Additional Top-up Required'), findsNothing);
      expect(find.text('Purchase requires verification'), findsOneWidget);
      expect(find.text('Payment successful'), findsNothing);
      realtime.connected = false;
      repo.balanceResponse = balance(2, 2);
      repo.lifecycleResponse = checkout('payment_failed', 3);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
      expect(find.text('Payment failed'), findsOneWidget);
      expect(provider.balance!.insufficientBalance, isTrue);
      expect(provider.lifecycle!.lifecycleVersion, 3);
      // Stale snapshots cannot reinstate processing or erase the current warning.
      repo.balanceResponse = balance(1, 1, warning: false);
      repo.lifecycleResponse = checkout('finalizing', 1);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
      expect(find.text('Payment failed'), findsOneWidget);
      expect(provider.balance!.insufficientBalance, isTrue);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets(
    'Home checkout requires paid backend confirmation and exposes safe retry navigation',
    (tester) async {
      tester.view.physicalSize = const Size(320, 1300);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final repo = HomeRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      final router = await mountHome(tester, provider);
      realtime.lifecycleHandler!(checkout('finalizing', 1));
      await tester.pump();
      expect(find.text('Processing checkout...'), findsOneWidget);
      realtime.lifecycleHandler!(checkout('review_required', 2));
      await tester.pump();
      expect(find.text('Purchase requires verification'), findsOneWidget);
      expect(find.text('Processing checkout...'), findsNothing);
      realtime.lifecycleHandler!(checkout('payment_failed', 3));
      await tester.pump();
      expect(find.text('Payment failed'), findsOneWidget);
      await tester.tap(find.text('Review Order / Retry Payment'));
      await tester.pumpAndSettle();
      expect(find.text('Order retry flow'), findsOneWidget);
      router.pop();
      await tester.pump();
      await tester.tap(find.text('Top Up Wallet'));
      await tester.pumpAndSettle();
      expect(find.text('Top-up flow'), findsOneWidget);
      router.pop();
      await tester.pump();
      realtime.lifecycleHandler!(
        checkout('completed', 4, paymentStatus: 'unpaid'),
      );
      await tester.pump();
      expect(find.text('Payment confirmation pending'), findsOneWidget);
      expect(find.text('Payment successful'), findsNothing);
      realtime.lifecycleHandler!(
        checkout('completed', 5, paymentStatus: 'paid'),
      );
      await tester.pump();
      expect(find.text('Payment successful'), findsOneWidget);
      expect(find.text('Your payment has been confirmed'), findsOneWidget);
      expect(find.text('60.000 ₫'), findsOneWidget);
      expect(find.text('10.000 ₫'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets('A completed session alone does not show payment success', (
    tester,
  ) async {
    final repo = HomeRepository()
      ..current = session(status: 'completed')
      ..lifecycleResponse = checkout('completed', 1, paymentStatus: 'unpaid');
    final provider = SessionProvider(
      repo: repo,
      realtimeService: FakeRealtimeService(),
    );
    final router = await mountHome(tester, provider);
    expect(find.text('Payment confirmation pending'), findsOneWidget);
    expect(find.text('Payment successful'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    router.dispose();
  });
}
