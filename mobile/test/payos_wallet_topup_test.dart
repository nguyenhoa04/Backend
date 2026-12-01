import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'package:smart_vending_app/features/wallet/data/models/payos_topup_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';
import 'package:smart_vending_app/features/wallet/presentation/providers/payos_topup_provider.dart';
import 'package:smart_vending_app/features/wallet/presentation/providers/wallet_provider.dart';
import 'package:smart_vending_app/features/wallet/presentation/screens/topup_screen.dart';
import 'helpers/debt_fakes.dart';
import 'home_screen_session_test.dart' show HomeAuth;
import 'debt_topup_test.dart' show RefreshOrders, RefreshSessions, walletJson;

Map<String, dynamic> fundingJson({
  String status = 'PENDING',
  String key = 'payos-key',
  String owner = 'user-live',
  String? transaction = 'credit-1',
  String? url,
}) => {
  'id': 'payos-topup-1',
  'user_id': owner,
  'idempotency_key': key,
  'status': status,
  'amount': 50000,
  'description': 'NTOPUP01',
  'note': null,
  'is_sandbox': true,
  'expired_at': '2027-01-01T00:00:00Z',
  'checkout_url': url ?? 'http://127.0.0.1:8787/sandbox/checkout/test',
  'qr_code': 'TEST-ONLY-QR',
  'paid_amount': status == 'CREDITED' ? 50000 : 0,
  'wallet_transaction_id': status == 'CREDITED' ? transaction : null,
  'wallet_balance_after': status == 'CREDITED' ? 40000 : null,
  'debt_applied': status == 'CREDITED' ? 10000 : null,
};

class MemoryFundingStorage extends TokenStorage {
  final records = <String, PendingTopUp>{};
  Completer<void>? gate;
  int counter = 0;
  @override
  Future<PendingTopUp?> getPendingPayosTopup(String userId) async =>
      records[userId];
  @override
  Future<PendingTopUp> getOrCreatePayosTopup(
    String userId,
    int amount,
    String? description,
  ) async {
    if (gate != null) await gate!.future;
    return records.putIfAbsent(
      userId,
      () => PendingTopUp(
        key: 'key-${++counter}',
        amount: amount,
        description: description,
      ),
    );
  }

  @override
  Future<void> savePendingPayosTopup(
    String userId,
    PendingTopUp pending,
  ) async => records[userId] = pending;
  @override
  Future<void> clearPayosTopup(String userId, String key) async {
    if (records[userId]?.key == key) records.remove(userId);
  }
}

class FundingRepository extends WalletRepository {
  FundingRepository() : super(api: testApi());
  final keys = <String>[];
  bool paid = false;
  int walletReads = 0, pollReads = 0, mockWrites = 0;
  PayosTopupModel? active;
  AppException? failure;
  Completer<void>? gate;
  @override
  Future<PayosTopupModel> createPayosTopup({
    required int amount,
    required String idempotencyKey,
    String? description,
  }) async {
    keys.add(idempotencyKey);
    if (gate != null) await gate!.future;
    if (failure != null) throw failure!;
    return active = PayosTopupModel.fromJson(
      fundingJson(key: idempotencyKey, status: paid ? 'CREDITED' : 'PENDING'),
    );
  }

  @override
  Future<PayosTopupModel?> pendingPayosTopup() async => active;
  @override
  Future<PayosTopupModel> refreshPayosTopup(String id) async {
    pollReads++;
    return active = PayosTopupModel.fromJson(
      fundingJson(
        key: active!.requestKey,
        status: paid ? 'CREDITED' : 'PENDING',
      ),
    );
  }

  @override
  Future<PayosTopupModel> cancelPayosTopup(String id) async =>
      active = PayosTopupModel.fromJson(
        fundingJson(key: active!.requestKey, status: 'CANCELLED'),
      );
  @override
  Future<WalletModel> getWallet(String userId) async {
    walletReads++;
    return WalletModel.fromJson(walletJson(paid ? 40000 : 0));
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
    mockWrites++;
    throw StateError(
      'Real funding screens must never call the mock credit API.',
    );
  }
}

void main() {
  test('Lost response and app restart retain the same funding key', () async {
    final repo = FundingRepository()..failure = const NetworkException();
    final storage = MemoryFundingStorage();
    final first = PayosTopupProvider(
      repository: repo,
      storage: storage,
      userId: 'user-live',
    );
    await first.create('user-live', 50000);
    expect(first.error, isNotNull);
    final original = repo.keys.single;
    first.dispose();
    repo.failure = null;
    final restarted = PayosTopupProvider(
      repository: repo,
      storage: storage,
      userId: 'user-live',
    );
    await restarted.restore('user-live');
    expect(repo.keys.last, original);
    expect(restarted.current!.credited, isFalse);
    repo.paid = true;
    await restarted.refresh('user-live');
    expect(restarted.current!.credited, isTrue);
    expect(storage.records, isEmpty);
    expect(repo.mockWrites, 0);
    restarted.dispose();
  });

  test(
    'Account change during persistence prevents an HTTP request using the new token',
    () async {
      final repo = FundingRepository();
      final storage = MemoryFundingStorage()..gate = Completer<void>();
      final state = PayosTopupProvider(
        repository: repo,
        storage: storage,
        userId: 'user-live',
      );
      final future = state.create('user-live', 50000);
      await Future<void>.delayed(Duration.zero);
      state.bindUser('other-user');
      storage.gate!.complete();
      await future;
      expect(repo.keys, isEmpty);
      expect(state.current, isNull);
      expect(state.pending, isNull);
      expect(state.busy, isFalse);
      state.dispose();
    },
  );

  test('Late funding response cannot update a signed-out account', () async {
    final repo = FundingRepository()..gate = Completer<void>();
    final state = PayosTopupProvider(
      repository: repo,
      storage: MemoryFundingStorage(),
      userId: 'user-live',
    );
    final future = state.create('user-live', 50000);
    await Future<void>.delayed(Duration.zero);
    state.bindUser(null);
    repo.gate!.complete();
    await future;
    expect(state.current, isNull);
    expect(state.busy, isFalse);
    state.dispose();
  });

  test(
    'New device recovers the backend pending request without making another link',
    () async {
      final repo = FundingRepository()
        ..active = PayosTopupModel.fromJson(fundingJson());
      final storage = MemoryFundingStorage();
      final state = PayosTopupProvider(
        repository: repo,
        storage: storage,
        userId: 'user-live',
      );
      await state.restore('user-live');
      expect(repo.keys, isEmpty);
      expect(storage.records['user-live']!.key, 'payos-key');
      await state.cancel('user-live');
      expect(state.current!.closed, isTrue);
      expect(storage.records, isEmpty);
      state.dispose();
    },
  );

  test('CREDITED without ledger evidence cannot claim successful funding', () {
    final invalid = PayosTopupModel.fromJson(
      fundingJson(status: 'CREDITED', transaction: null),
    );
    expect(invalid.credited, isFalse);
    expect(invalid.needsReview, isTrue);
    expect(
      PayosTopupModel.fromJson(
        fundingJson(url: 'javascript:alert(1)'),
      ).safeCheckoutUri,
      isNull,
    );
    expect(
      PayosTopupModel.fromJson(
        fundingJson(url: 'http://evil.example/pay'),
      ).safeCheckoutUri,
      isNull,
    );
  });

  testWidgets(
    'QR waits for verified credit, then refreshes wallet, debt, orders and session',
    (tester) async {
      tester.view.physicalSize = const Size(320, 1200);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final repo = FundingRepository();
      final controller = PayosTopupProvider(
        repository: repo,
        storage: MemoryFundingStorage(),
        userId: 'user-live',
      );
      final wallet = WalletProvider(repo: repo);
      await wallet.loadWallet('user-live');
      final debts = FakeDebtRepository();
      final orders = RefreshOrders();
      final sessions = RefreshSessions();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authProvider.overrideWith((ref) => HomeAuth()),
            payosTopupProvider.overrideWith((ref) => controller),
            walletProvider.overrideWith((ref) => wallet),
            debtProvider.overrideWith((ref) => DebtProvider(repository: debts)),
            orderProvider.overrideWith((ref) => orders),
            sessionProvider.overrideWith((ref) => sessions),
          ],
          child: MaterialApp(
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: const TextScaler.linear(1.4)),
              child: child!,
            ),
            home: const TopUpScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('50.000 đ'));
      await tester.ensureVisible(find.text('Nạp tiền'));
      await tester.tap(find.text('Nạp tiền'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Tạo mã QR'));
      await tester.pumpAndSettle();
      expect(find.byType(QrImageView), findsOneWidget);
      expect(find.text('Nạp tiền thành công'), findsNothing);
      expect(wallet.wallet!.balanceVnd, 0);
      expect(repo.mockWrites, 0);
      final check = find.text('Tôi đã chuyển tiền – kiểm tra');
      await tester.ensureVisible(check);
      await tester.tap(check);
      await tester.pumpAndSettle();
      expect(find.text('Nạp tiền thành công'), findsNothing);
      repo.paid = true;
      await tester.tap(check);
      await tester.pumpAndSettle();
      expect(find.text('Nạp tiền thành công'), findsOneWidget);
      expect(wallet.wallet!.balanceVnd, 40000);
      expect(find.text('Đã trả nợ: 10.000 đ'), findsOneWidget);
      expect(orders.refreshes, 1);
      expect(sessions.refreshes, 1);
      expect(debts.refreshes, greaterThanOrEqualTo(1));
      expect(repo.mockWrites, 0);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
