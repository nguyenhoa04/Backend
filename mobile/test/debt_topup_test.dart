import 'dart:async';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';
import 'package:smart_vending_app/features/wallet/presentation/providers/wallet_provider.dart';
import 'package:smart_vending_app/features/wallet/presentation/screens/mock_topup_screen.dart';
import 'package:smart_vending_app/features/orders/data/repositories/order_repository.dart';
import 'package:smart_vending_app/features/orders/presentation/providers/order_provider.dart';
import 'package:smart_vending_app/features/sessions/data/repositories/session_repository.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'helpers/debt_fakes.dart';
import 'home_screen_session_test.dart' show HomeAuth;

Map<String, dynamic> walletJson(int amount) => {
  'id': 'wallet-1',
  'user_id': 'user-live',
  'balance': '$amount.00',
  'currency': 'VND',
  'is_active': true,
  'created_at': '2026-10-16T10:00:00Z',
  'updated_at': '2026-10-16T10:00:00Z',
};

Map<String, dynamic> transactionJson(int amount) => {
  'id': 'topup-1',
  'wallet_id': 'wallet-1',
  'order_id': null,
  'transaction_code': 'TOPUP-1',
  'transaction_type': 'topup',
  'direction': 'credit',
  'status': 'completed',
  'amount': '$amount.00',
  'balance_before': '0.00',
  'balance_after': '$amount.00',
  'description': 'Top-up',
  'created_at': '2026-10-16T10:00:00Z',
  'updated_at': '2026-10-16T10:00:00Z',
};

class TopupRepository extends WalletRepository {
  TopupRepository() : super(api: testApi());
  final keys = <String>[];
  final amounts = <int>[];
  AppException? failure;
  Completer<void>? responseGate;
  int repaid = 10000;
  int walletReads = 0;
  VoidCallback? onTopup;
  @override
  Future<WalletModel> getWallet(String userId) async {
    walletReads++;
    return WalletModel.fromJson(walletJson(40000));
  }

  @override
  Future<List<WalletTransactionModel>> getTransactions(
    String walletId, {
    int offset = 0,
    int limit = 50,
  }) async => [];
  @override
  Future<({WalletModel wallet, WalletTransactionModel transaction})> topUp(
    String userId, {
    required int amount,
    String? description,
    required String idempotencyKey,
  }) async {
    keys.add(idempotencyKey);
    amounts.add(amount);
    if (responseGate != null) await responseGate!.future;
    if (failure != null) throw failure!;
    onTopup?.call();
    return (
      wallet: WalletModel.fromJson(walletJson(amount - repaid)),
      transaction: WalletTransactionModel.fromJson(transactionJson(amount)),
    );
  }
}

class PendingTopupStorage extends TokenStorage {
  @override
  Future<PendingTopUp?> getPendingTopup(String userId) async =>
      const PendingTopUp(
        key: 'restored-topup-key',
        amount: 50000,
        description: 'Repay debt',
      );
}

class SuccessfulTopupStorage extends TokenStorage {
  @override
  Future<PendingTopUp?> getPendingTopup(String userId) async => null;
  @override
  Future<PendingTopUp> getOrCreateTopup(
    String userId,
    int amount,
    String? description,
  ) async => PendingTopUp(
    key: 'success-key',
    amount: amount,
    description: description,
  );
  @override
  Future<void> clearTopup(String userId, String key) async {}
}

class RefreshOrders extends OrderProvider {
  RefreshOrders() : super(repo: OrderRepository(api: testApi()));
  int refreshes = 0;
  @override
  Future<void> refreshOrders({String? userId}) async {
    refreshes++;
  }
}

class RefreshSessions extends SessionProvider {
  RefreshSessions() : super(repo: SessionRepository(api: testApi()));
  int refreshes = 0;
  @override
  Future<void> refresh({String? userId}) async {
    refreshes++;
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
  final persisted = <String, String>{};
  late Directory directory;
  TokenStorage storage() =>
      TokenStorage(fallbackFile: File('${directory.path}/auth.json'));
  var failReads = false;
  setUp(() {
    directory = Directory.systemTemp.createTempSync('task5-topup-');
    persisted.clear();
    failReads = false;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          final arguments = call.arguments as Map;
          final key = arguments['key'] as String;
          switch (call.method) {
            case 'read':
              if (failReads) throw PlatformException(code: 'unavailable');
              return persisted[key];
            case 'write':
              persisted[key] = arguments['value'] as String;
              return null;
            case 'delete':
              persisted.remove(key);
              return null;
            default:
              throw UnsupportedError(call.method);
          }
        });
  });
  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
    directory.deleteSync(recursive: true);
  });

  test(
    'Top-up sends integer VND and stable idempotency header using the existing API contract',
    () async {
      final api = RecordingApi()
        ..respond = (path, data, query) async => {
          'wallet': walletJson(40000),
          'transaction': transactionJson(50000),
        };
      final repository = WalletRepository(api: api);
      final result = await repository.topUp(
        'user-live',
        amount: 50000,
        idempotencyKey: 'stable-topup',
      );
      expect(api.calls.single.path, '/wallets/users/user-live/topup');
      expect(api.calls.single.headers, {'Idempotency-Key': 'stable-topup'});
      expect(api.calls.single.data, {'amount': '50000'});
      expect(result.wallet.balanceVnd, 40000);
    },
  );

  for (final debt in [0, 10000, 50000]) {
    test(
      'Committed top-up receipt reports $debt debt allocation using exact integer VND',
      () async {
        final repo = TopupRepository()..repaid = debt;
        final wallet = WalletProvider(repo: repo, topupStorage: storage());
        expect(await wallet.topUp('user-live', 50000), isTrue);
        expect(wallet.lastTopupDebtApplied, debt);
        expect(wallet.lastTopupWalletBalance, 50000 - debt);
        expect(await storage().getPendingTopup('user-live'), isNull);
        wallet.dispose();
      },
    );
  }

  test(
    'Lost response, app restart and repeated retries preserve the same persisted request',
    () async {
      final repo = TopupRepository()..failure = const TimeoutException();
      final first = WalletProvider(repo: repo, topupStorage: storage());
      expect(
        await first.topUp('user-live', 50000, description: 'Repay debt'),
        isFalse,
      );
      final key = repo.keys.single;
      first.dispose();
      final restarted = WalletProvider(repo: repo, topupStorage: storage());
      await restarted.restorePendingTopup('user-live');
      expect(restarted.pendingTopup!.amount, 50000);
      expect(restarted.pendingTopup!.description, 'Repay debt');
      expect(await restarted.topUp('user-live', 60000), isFalse);
      expect(repo.keys, [key]);
      repo.failure = const ApiException(message: 'Processing', statusCode: 409);
      expect(
        await restarted.topUp('user-live', 50000, description: 'Repay debt'),
        isFalse,
      );
      repo.failure = null;
      expect(
        await restarted.topUp('user-live', 50000, description: 'Repay debt'),
        isTrue,
      );
      expect(repo.keys, [key, key, key]);
      expect(restarted.transactions.map((item) => item.id), ['topup-1']);
      expect(await restarted.topUp('user-live', 50000), isTrue);
      expect(repo.keys.last, isNot(key));
      restarted.dispose();
    },
  );

  test(
    'Concurrent taps issue one top-up; logout cannot publish its late wallet result',
    () async {
      final repo = TopupRepository()..responseGate = Completer<void>();
      final wallet = WalletProvider(repo: repo, topupStorage: storage());
      final first = wallet.topUp('user-live', 50000);
      expect(await wallet.topUp('user-live', 50000), isFalse);
      while (repo.keys.isEmpty) {
        await Future<void>.delayed(Duration.zero);
      }
      wallet.reset();
      repo.responseGate!.complete();
      expect(await first, isFalse);
      expect(repo.keys, hasLength(1));
      expect(wallet.wallet, isNull);
      expect(wallet.lastTopupDebtApplied, isNull);
      wallet.dispose();
    },
  );

  test(
    'Unreadable attempt storage fails before HTTP; pending keys remain owner scoped',
    () async {
      final repo = TopupRepository();
      final wallet = WalletProvider(repo: repo, topupStorage: storage());
      failReads = true;
      expect(await wallet.topUp('user-live', 50000), isFalse);
      expect(repo.keys, isEmpty);
      failReads = false;
      await storage().getOrCreateTopup('other-user', 50000, null);
      await wallet.restorePendingTopup('user-live');
      expect(wallet.pendingTopup, isNull);
      expect(await wallet.topUp('user-live', 50000), isTrue);
      expect(await storage().getPendingTopup('other-user'), isNotNull);
      wallet.dispose();
    },
  );

  test(
    'Definitively rejected top-up permits a new request while server failures retain identity',
    () async {
      final repo = TopupRepository()
        ..failure = const ApiException(message: 'Unavailable', statusCode: 503);
      final wallet = WalletProvider(repo: repo, topupStorage: storage());
      expect(await wallet.topUp('user-live', 50000), isFalse);
      final key = repo.keys.single;
      repo.failure = const ApiException(message: 'Invalid', statusCode: 400);
      expect(await wallet.topUp('user-live', 50000), isFalse);
      expect(repo.keys.last, key);
      repo.failure = null;
      expect(await wallet.topUp('user-live', 50000), isTrue);
      expect(repo.keys.last, isNot(key));
      wallet.dispose();
    },
  );

  testWidgets(
    'Top-up screen restores an uncertain request and fits narrow large-text layouts',
    (tester) async {
      tester.view.physicalSize = const Size(320, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final wallet = WalletProvider(
        repo: TopupRepository(),
        topupStorage: PendingTopupStorage(),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authProvider.overrideWith((ref) => HomeAuth()),
            walletProvider.overrideWith((ref) => wallet),
            debtProvider.overrideWith(
              (ref) => DebtProvider(repository: FakeDebtRepository()),
            ),
          ],
          child: MaterialApp(
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: const TextScaler.linear(1.4)),
              child: child!,
            ),
            home: const MockTopUpScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('50000'), findsOneWidget);
      expect(find.text('Repay debt'), findsOneWidget);
      expect(find.textContaining('chưa được xác nhận'), findsOneWidget);
      await tester.ensureVisible(find.text('Nạp tiền'));
      expect(tester.takeException(), isNull);
    },
  );

  for (final enabled in [true, false]) {
    testWidgets(
      'Successful top-up refreshes debt, wallet, orders and receipts with creation flag $enabled',
      (tester) async {
        final repo = TopupRepository();
        final debts = FakeDebtRepository()
          ..response = debtSummaryJson(enabled: enabled, minimum: 12000);
        repo.onTopup = () => debts.response = debtSummaryJson(
          debt: 0,
          wallet: 40000,
          accepted: true,
          enabled: enabled,
          minimum: 12000,
        );
        final debtState = DebtProvider(repository: debts);
        final wallet = WalletProvider(
          repo: repo,
          topupStorage: SuccessfulTopupStorage(),
        );
        final orders = RefreshOrders();
        final sessions = RefreshSessions();
        final router = GoRouter(
          initialLocation: '/topup',
          routes: [
            GoRoute(
              path: '/topup',
              builder: (context, state) => const MockTopUpScreen(),
            ),
          ],
        );
        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              authProvider.overrideWith((ref) => HomeAuth()),
              walletProvider.overrideWith((ref) => wallet),
              debtProvider.overrideWith((ref) => debtState),
              orderProvider.overrideWith((ref) => orders),
              sessionProvider.overrideWith((ref) => sessions),
            ],
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('50.000 đ'));
        final submit = find.text('Nạp tiền');
        await tester.ensureVisible(submit);
        await tester.tap(submit);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Xác nhận'));
        await tester.pumpAndSettle();
        expect(find.text('Đã trả nợ: 10.000 đ'), findsOneWidget);
        expect(find.text('Số dư ví sau giao dịch: 40.000 đ'), findsOneWidget);
        expect(debtState.summary!.outstandingDebtTotal, 0);
        expect(repo.walletReads, 1);
        expect(orders.refreshes, 1);
        expect(sessions.refreshes, 1);
        await tester.pumpWidget(const SizedBox());
        router.dispose();
      },
    );
  }
}
