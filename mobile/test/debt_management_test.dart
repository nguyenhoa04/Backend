import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/api_error_parser.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/money/vnd.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:smart_vending_app/features/auth/presentation/screens/login_screen.dart';
import 'package:smart_vending_app/features/debt/data/models/debt_models.dart';
import 'package:smart_vending_app/features/debt/data/repositories/debt_repository.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'package:smart_vending_app/features/debt/presentation/screens/debt_screen.dart';
import 'package:smart_vending_app/features/debt/presentation/screens/terms_screen.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/debt_summary_card.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/unlock_error_card.dart';
import 'package:smart_vending_app/features/orders/presentation/providers/order_provider.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/session_checkout_status.dart';
import 'helpers/debt_fakes.dart';
import 'helpers/registration_fakes.dart';
import 'payment_retry_test.dart' show RetryRepository;
import 'session_cart_live_test.dart'
    show FakeRealtimeService, FakeSessionRepository;
import 'session_lifecycle_test.dart' show lifecycle;

SessionLifecycleModel debtReceipt({
  int version = 4,
  int remaining = 10000,
  String payment = 'partially_paid',
  String status = 'completed',
  int charged = 50000,
}) => SessionLifecycleModel.fromJson({
  'session_id': 'session-live',
  'status': status,
  'session_status': status == 'completed' ? 'completed' : 'pending_checkout',
  'order_id': 'order-live',
  'payment_status': payment,
  'final_amount': '60000.00',
  'total': 60000,
  'charged': charged,
  'debt_original': 60000 - charged,
  'debt_remaining': remaining,
  'debt_id': 'debt-1',
  'settlement_state': status == 'review_required'
      ? 'REVIEW_REQUIRED'
      : payment == 'paid' && remaining == 0
      ? 'FULLY_PAID'
      : 'SETTLED_WITH_DEBT',
  'wallet_balance_after': 0,
  'lifecycle_version': version,
  'updated_at': '2026-10-16T10:00:00Z',
});

class ConsentAuth extends AuthProvider {
  ConsentAuth()
    : super(
        authRepo: AuthRepository(api: testApi()),
        tokenStorage: TokenStorage(),
      );
  String? registeredVersion;
  String? registeredHash;
  Map<String, dynamic>? registeredAccountConsents;
  Map<String, dynamic>? registeredDemoAcknowledgements;
  int registerCalls = 0;
  int logins = 0;
  @override
  Future<bool> register({
    required String email,
    required String fullName,
    required String password,
    String? phoneNumber,
    Map<String, dynamic>? accountConsents,
    Map<String, dynamic>? demoAcknowledgements,
    String? termsVersion,
    String? displayedContentHash,
  }) async {
    registerCalls++;
    registeredVersion = termsVersion;
    registeredHash = displayedContentHash;
    registeredAccountConsents = accountConsents;
    registeredDemoAcknowledgements = demoAcknowledgements;
    return false; // Keep the screen mounted to inspect the submission.
  }

  @override
  Future<bool> login({required String email, required String password}) async {
    logins++;
    return false;
  }
}

class MemoryPaymentStorage extends TokenStorage {
  @override
  Future<String> getOrCreatePaymentKey(String orderId) async =>
      'legacy-payment-key';
  @override
  Future<void> clearPaymentKey(String orderId) async {}
}

class RejectingUnlockRepository extends FakeSessionRepository {
  final AppException failure;
  RejectingUnlockRepository(this.failure);
  @override
  Future<SessionModel?> requestUnlock(String cabinetCode) async =>
      throw failure;
}

Future<void> mount(
  WidgetTester tester,
  Widget child,
  DebtProvider debt, {
  List<Override> overrides = const [],
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [debtProvider.overrideWith((ref) => debt), ...overrides],
      child: MaterialApp(
        home: Scaffold(body: SingleChildScrollView(child: child)),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test(
    'Debt API uses owner-scoped paths, pagination, consent version and integer VND',
    () async {
      final api = RecordingApi();
      api.respond = (path, data, query) async {
        if (path == '/terms/current') {
          return {
            'terms_version': 'v2',
            'document_url': null,
            'document_sha256': null,
            'acceptance_required_for_purchase': true,
          };
        }
        if (path == '/terms/acceptance') return {'accepted': true};
        if (path == '/debts/summary') return debtSummaryJson();
        if (path == '/debts/debt-1') return debtJson();
        if (path == '/debts') {
          return {
            'total': 2,
            'items': [
              debtJson(id: query!['offset'] == 0 ? 'debt-1' : 'debt-2'),
            ],
          };
        }
        return {'total': 0, 'items': []};
      };
      final repo = DebtRepository(api: api);
      expect((await repo.currentTerms()).version, 'v2');
      expect(await repo.hasAcceptedCurrentTerms(), isTrue);
      await repo.acceptTerms('v2', displayedContentHash: fixtureTermsHash);
      expect(api.calls.last.data, {
        'terms_version': 'v2',
        'displayed_content_hash': fixtureTermsHash,
      });
      expect((await repo.summary()).requiredTopup, 30000);
      expect((await repo.debts()).map((item) => item.id), ['debt-1', 'debt-2']);
      expect((await repo.debt('debt-1')).remainingAmount, 10000);
      expect(await repo.repayments(), isEmpty);
      expect(
        api.calls.any((call) => call.query?.containsKey('user_id') == true),
        isFalse,
      );
      expect(
        () => DebtSummary.fromJson({
          ...debtSummaryJson(),
          'required_topup': 30000.5,
        }),
        throwsFormatException,
      );
      expect(wholeVndOrNull('50000.00'), 50000);
      expect(wholeVndOrNull('50000.25'), isNull);
    },
  );

  test(
    'Latest REST refresh wins and logout invalidates in-flight financial state',
    () async {
      final repo = FakeDebtRepository();
      final first = Completer<DebtSummary>();
      repo.getSummary = () => first.future;
      final state = DebtProvider(repository: repo);
      final old = state.refresh();
      await Future<void>.delayed(Duration.zero);
      repo.getSummary = () async => DebtSummary.fromJson(
        debtSummaryJson(debt: 0, wallet: 20000, accepted: true),
      );
      await state.refresh();
      first.complete(DebtSummary.fromJson(debtSummaryJson()));
      await old;
      expect(state.summary!.outstandingDebtTotal, 0);
      expect(state.summary!.purchaseEligible, isTrue);
      final pending = Completer<DebtSummary>();
      repo.getSummary = () => pending.future;
      final logoutRace = state.refresh();
      await Future<void>.delayed(Duration.zero);
      state.reset();
      pending.complete(DebtSummary.fromJson(debtSummaryJson()));
      await logoutRace;
      expect(state.summary, isNull);
      state.dispose();
    },
  );

  test(
    'Offline recovery retains known debt then updates after reconnect or restart',
    () async {
      final repo = FakeDebtRepository();
      final state = DebtProvider(repository: repo);
      await state.refresh();
      repo.failure = const NetworkException();
      await state.refresh();
      expect(state.summary!.outstandingDebtTotal, 10000);
      expect(state.error, isNotNull);
      repo.failure = null;
      repo.response = debtSummaryJson(debt: 0, wallet: 20000, accepted: true);
      repo.accepted = true;
      await state.refresh();
      expect(state.error, isNull);
      expect(state.purchaseBlocked, isFalse);
      final restarted = DebtProvider(repository: repo);
      await restarted.refresh();
      expect(restarted.summary!.requiredTopup, 0);
      expect(restarted.accepted, isTrue);
      state.dispose();
      restarted.dispose();
    },
  );

  testWidgets(
    'Registration requires explicit consent to the loaded current version',
    (tester) async {
      final repo = FakeDebtRepository();
      final debt = DebtProvider(repository: repo);
      final auth = ConsentAuth();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            debtProvider.overrideWith((ref) => debt),
            authProvider.overrideWith((ref) => auth),
            registrationTermsProvider.overrideWith(
              (ref) => registrationController(),
            ),
          ],
          child: const MaterialApp(
            home: LoginScreen(initialRegisterMode: true),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'Test User');
      await tester.enterText(fields.at(1), 'test@example.com');
      await tester.enterText(fields.at(3), 'test-password');
      FocusManager.instance.primaryFocus?.unfocus();
      tester.testTextInput.hide();
      await tester.pumpAndSettle();
      final create = find.widgetWithText(ElevatedButton, 'Tạo tài khoản');
      await tester.ensureVisible(create);
      expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
      expect(auth.registeredVersion, isNull);
      final checkbox = find.byKey(
        const ValueKey('registration-purchase-checkbox'),
      );
      await tester.ensureVisible(checkbox);
      await tester.pumpAndSettle();
      await tester.tap(checkbox);
      await tester.pump();
      expect(tester.widget<ElevatedButton>(create).onPressed, isNotNull);
      await tester.ensureVisible(create);
      await tester.pumpAndSettle();
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(auth.registeredVersion, 'terms-v1');
      expect(auth.registeredHash, fixtureTermsHash);
      repo.version = 'terms-v2';
      await debt.loadTerms();
      await tester.pump();
      expect(tester.widget<Checkbox>(checkbox).value, isFalse);
    },
  );

  testWidgets('Login is available without terms or debt acceptance', (
    tester,
  ) async {
    final repo = FakeDebtRepository()..failure = const NetworkException();
    final auth = ConsentAuth();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          debtProvider.overrideWith((ref) => DebtProvider(repository: repo)),
          authProvider.overrideWith((ref) => auth),
          registrationTermsProvider.overrideWith(
            (ref) => registrationController(),
          ),
        ],
        child: const MaterialApp(home: LoginScreen()),
      ),
    );
    await tester.enterText(
      find.byType(TextFormField).at(0),
      'test@example.com',
    );
    await tester.enterText(find.byType(TextFormField).at(1), 'test-password');
    final signIn = find.widgetWithText(ElevatedButton, 'Đăng nhập');
    await tester.ensureVisible(signIn);
    await tester.tap(signIn);
    await tester.pumpAndSettle();
    expect(auth.logins, 1);
    expect(find.byType(CheckboxListTile), findsNothing);
    expect(repo.refreshes, 0);
  });

  testWidgets(
    'Existing users accept terms with an explicit checkbox before submitting',
    (tester) async {
      final repo = FakeDebtRepository();
      final state = DebtProvider(repository: repo);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [debtProvider.overrideWith((ref) => state)],
          child: const MaterialApp(home: TermsScreen()),
        ),
      );
      await tester.pumpAndSettle();
      final submit = find.widgetWithText(FilledButton, 'Chấp nhận điều khoản');
      expect(tester.widget<FilledButton>(submit).onPressed, isNull);
      await tester.tap(find.byType(CheckboxListTile));
      await tester.pump();
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(repo.acceptedVersions, ['terms-v1']);
      expect(state.accepted, isTrue);
    },
  );

  for (final width in [320.0, 768.0]) {
    testWidgets(
      'Debt warning and repayment details fit width $width with large text',
      (tester) async {
        tester.view.physicalSize = Size(width, 1400);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final allocation = {
          'id': 'allocation-1',
          'debt_id': 'debt-1',
          'wallet_transaction_id': 'ledger-1',
          'topup_id': 'topup-1',
          'amount': 5000,
          'repaid_at': '2026-10-16T11:00:00Z',
        };
        final repo = FakeDebtRepository()
          ..records = [
            DebtRecord.fromJson(debtJson(repayments: [allocation])),
          ];
        final state = DebtProvider(repository: repo);
        await tester.pumpWidget(
          ProviderScope(
            overrides: [debtProvider.overrideWith((ref) => state)],
            child: MaterialApp(
              builder: (context, child) => MediaQuery(
                data: MediaQuery.of(
                  context,
                ).copyWith(textScaler: const TextScaler.linear(1.4)),
                child: child!,
              ),
              home: const DebtScreen(debtId: 'debt-1'),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Tạm thời chưa thể mua hàng'), findsOneWidget);
        expect(find.text('Cần nạp thêm: 30.000 đ'), findsOneWidget);
        await tester.scrollUntilVisible(find.text('5.000 đ'), 250);
        expect(find.textContaining('Mã nạp: topup-1'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Feature flag OFF keeps the debt-free legacy dashboard unchanged',
    (tester) async {
      final repo = FakeDebtRepository()
        ..response = debtSummaryJson(debt: 0, enabled: false);
      final state = DebtProvider(repository: repo);
      await state.refresh();
      await mount(tester, const DebtSummaryCard(), state);
      expect(state.purchaseBlocked, isFalse);
      expect(find.text('Tạm thời chưa thể mua hàng'), findsNothing);
      expect(find.text('Chấp nhận điều khoản'), findsNothing);
    },
  );

  for (final width in [320.0, 768.0]) {
    testWidgets(
      'Flag OFF retains debt blocking and Backend minimum at width $width',
      (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final repo = FakeDebtRepository()
          ..response = debtSummaryJson(enabled: false, minimum: 12000);
        final state = DebtProvider(repository: repo);
        await state.refresh();
        await mount(tester, const DebtSummaryCard(), state);
        expect(state.purchaseBlocked, isTrue);
        expect(find.text('Tạm thời chưa thể mua hàng'), findsOneWidget);
        expect(find.text('Số dư tối thiểu: 12.000 đ'), findsOneWidget);
        expect(find.text('Cần nạp thêm: 22.000 đ'), findsOneWidget);
        expect(find.text('Nạp tiền / Trả nợ'), findsOneWidget);
        expect(find.text('Chấp nhận điều khoản'), findsNothing);
        expect(tester.takeException(), isNull);
        // REST recovery after repayment uses the Backend's eligibility result.
        repo.response = debtSummaryJson(
          debt: 0,
          wallet: 40000,
          enabled: false,
          minimum: 12000,
        );
        await state.refresh();
        await tester.pumpAndSettle();
        expect(state.purchaseBlocked, isFalse);
        expect(find.text('Tạm thời chưa thể mua hàng'), findsNothing);
        final restarted = DebtProvider(repository: repo);
        await restarted.refresh();
        expect(restarted.summary!.minimumBalance, 12000);
        expect(restarted.summary!.purchaseEligible, isTrue);
        restarted.dispose();
      },
    );
  }

  testWidgets(
    'Unlock rejection displays Backend 12000 minimum and 1 VND shortfall',
    (tester) async {
      final error = AppException(
        errorCode: 'INSUFFICIENT_BALANCE_TO_UNLOCK',
        message: 'Denied',
        details: {
          'debt_total': 0,
          'wallet_balance': 11999,
          'minimum_balance': 12000,
          'required_topup': 1,
        },
      );
      final sessions = SessionProvider(repo: RejectingUnlockRepository(error));
      await expectLater(
        sessions.requestUnlock('CAB-TEST'),
        throwsA(same(error)),
      );
      final state = DebtProvider(repository: FakeDebtRepository());
      await mount(
        tester,
        const UnlockErrorCard(),
        state,
        overrides: [sessionProvider.overrideWith((ref) => sessions)],
      );
      expect(find.text('Số dư tối thiểu: 12.000 đ'), findsOneWidget);
      expect(find.text('Cần nạp thêm: 1 đ'), findsOneWidget);
      expect(sessions.currentSession, isNull);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Debt warning actions open terms and top-up without blocking wallet access',
    (tester) async {
      final debt = DebtProvider(repository: FakeDebtRepository());
      await debt.refresh();
      final router = GoRouter(
        routes: [
          GoRoute(
            path: '/',
            builder: (context, state) =>
                const Scaffold(body: DebtSummaryCard()),
          ),
          GoRoute(
            path: '/terms',
            builder: (context, state) =>
                const Scaffold(body: Text('Terms flow')),
          ),
          GoRoute(
            path: '/topup',
            builder: (context, state) =>
                const Scaffold(body: Text('Repayment flow')),
          ),
        ],
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [debtProvider.overrideWith((ref) => debt)],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.tap(find.text('Chấp nhận điều khoản'));
      await tester.pumpAndSettle();
      expect(find.text('Terms flow'), findsOneWidget);
      router.pop();
      await tester.pumpAndSettle();
      await tester.tap(find.text('Nạp tiền / Trả nợ'));
      await tester.pumpAndSettle();
      expect(find.text('Repayment flow'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      router.dispose();
    },
  );

  for (final code in [
    'OUTSTANDING_DEBT',
    'INSUFFICIENT_BALANCE_TO_UNLOCK',
    'TERMS_ACCEPTANCE_REQUIRED',
  ]) {
    testWidgets(
      'Rejected unlock $code exposes Backend amounts and recovery actions',
      (tester) async {
        final request = RequestOptions(path: '/sessions/request-unlock');
        final error = ApiErrorParser.parse(
          DioException(
            requestOptions: request,
            type: DioExceptionType.badResponse,
            response: Response(
              requestOptions: request,
              statusCode: 409,
              data: {
                'error': {
                  'code': code,
                  'message': 'Denied',
                  'details': {
                    'debt_total': 10000,
                    'wallet_balance': 0,
                    'minimum_balance': 20000,
                    'required_topup': 30000,
                  },
                },
              },
            ),
          ),
        );
        final sessions = SessionProvider(
          repo: RejectingUnlockRepository(error),
        );
        await expectLater(
          sessions.requestUnlock('CAB-TEST'),
          throwsA(same(error)),
        );
        final state = DebtProvider(repository: FakeDebtRepository());
        await mount(
          tester,
          const UnlockErrorCard(),
          state,
          overrides: [sessionProvider.overrideWith((ref) => sessions)],
        );
        expect(find.text('Cần nạp thêm: 30.000 đ'), findsOneWidget);
        expect(find.text('Số dư tối thiểu: 20.000 đ'), findsOneWidget);
        expect(find.text('Nạp tiền / Trả nợ'), findsOneWidget);
        expect(sessions.currentSession, isNull);
        if (code == 'TERMS_ACCEPTANCE_REQUIRED') {
          expect(find.text('Đọc và chấp thuận điều khoản'), findsOneWidget);
        }
      },
    );
  }

  testWidgets(
    'Partial and zero capture receipts never display full payment success',
    (tester) async {
      for (final charged in [0, 50000]) {
        final receipt = debtReceipt(
          charged: charged,
          remaining: 60000 - charged,
          payment: charged == 0 ? 'unpaid' : 'partially_paid',
        );
        expect(receipt.isCompleted, isTrue);
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: SessionCheckoutStatus(lifecycle: receipt),
              ),
            ),
          ),
        );
        expect(find.text('Thanh toán thành công'), findsNothing);
        expect(find.text('Tổng đơn hàng: 60.000 đ'), findsOneWidget);
        expect(
          find.text('Đã thanh toán: ${charged == 0 ? '0' : '50.000'} đ'),
          findsOneWidget,
        );
        expect(find.text('Nạp tiền để trả nợ'), findsOneWidget);
        expect(
          find.textContaining(
            charged == 0 ? 'CHƯA THANH TOÁN' : 'THANH TOÁN MỘT PHẦN',
          ),
          findsOneWidget,
        );
      }
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SessionCheckoutStatus(
              lifecycle: debtReceipt(status: 'review_required'),
            ),
          ),
        ),
      );
      expect(find.text('Giao dịch cần được xác minh'), findsOneWidget);
      expect(find.text('Thanh toán thành công'), findsNothing);
      final bareAck = SessionLifecycleModel.fromJson({
        'session_id': 'session-live',
        'status': 'completed',
        'session_status': 'completed',
        'ack_state': 'COMPLETED',
        'order_id': 'order-live',
        'payment_status': 'unpaid',
        'final_amount': '60000',
        'updated_at': '2026-10-16T10:00:00Z',
      });
      expect(bareAck.isCompleted, isFalse);
      expect(
        debtReceipt(payment: 'paid', remaining: 10000).isCompleted,
        isFalse,
      );
      expect(
        debtReceipt(payment: 'unpaid', remaining: 10000).isCompleted,
        isFalse,
      );
    },
  );

  test(
    'Repayment receipt survives stale WebSocket events and REST reconnect recovery',
    () async {
      final repo = FakeSessionRepository();
      final socket = FakeRealtimeService();
      var financialRefreshes = 0;
      final sessions = SessionProvider(
        repo: repo,
        realtimeService: socket,
        onFinancialRefresh: () async {
          financialRefreshes++;
        },
      );
      sessions.watchTempCartForSession('session-live');
      socket.lifecycleHandler!(debtReceipt());
      socket.lifecycleHandler!(
        debtReceipt(version: 5, remaining: 0, payment: 'paid'),
      );
      socket.lifecycleHandler!(debtReceipt(version: 4));
      expect(sessions.lifecycle!.debtRemaining, 0);
      expect(sessions.lifecycle!.debtOriginal, 10000);
      expect(sessions.lifecycle!.charged, 50000);
      repo.lifecycleResponse = debtReceipt(
        version: 6,
        remaining: 0,
        payment: 'paid',
      );
      await sessions.loadLifecycleForSession('session-live');
      socket.onConnected?.call();
      await Future<void>.delayed(Duration.zero);
      expect(sessions.lifecycle!.lifecycleVersion, 6);
      expect(financialRefreshes, 4);
      sessions.dispose();
    },
  );

  test(
    'Legacy full-order payment retry is blocked for every debt-backed order',
    () async {
      final debtRepo = FakeDebtRepository()
        ..records = [DebtRecord.fromJson(debtJson())];
      final payments = RetryRepository();
      final orders = OrderProvider(repo: payments, debtRepository: debtRepo);
      expect(await orders.payOrder('order-live'), isFalse);
      expect(payments.keys, isEmpty);
      debtRepo.records = [DebtRecord.fromJson(debtJson(remaining: 0))];
      expect(await orders.payOrder('order-live'), isFalse);
      expect(payments.keys, isEmpty);
      orders.dispose();
    },
  );

  test(
    'An unavailable debt check cannot send a legacy full-order debit',
    () async {
      final debtRepo = FakeDebtRepository()..failure = const NetworkException();
      final payments = RetryRepository();
      final orders = OrderProvider(repo: payments, debtRepository: debtRepo);
      orders.selectOrder(lifecycle('payment_failed', 1).order!);
      expect(orders.canRetryPayment(orders.selectedOrder!), isFalse);
      expect(await orders.payOrder('order-live'), isFalse);
      expect(payments.keys, isEmpty);
      orders.dispose();
    },
  );

  test(
    'Feature flag OFF and no debt preserve the existing full-payment retry',
    () async {
      final debts = FakeDebtRepository()
        ..response = debtSummaryJson(debt: 0, enabled: false);
      final payments = RetryRepository();
      final orders = OrderProvider(
        repo: payments,
        debtRepository: debts,
        paymentStorage: MemoryPaymentStorage(),
      );
      expect(await orders.payOrder('order-live'), isTrue);
      expect(payments.keys, ['legacy-payment-key']);
      expect(orders.selectedOrder!.paymentStatus, 'paid');
      orders.dispose();
    },
  );
}
