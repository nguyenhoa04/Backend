import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/debt/data/repositories/debt_repository.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'package:smart_vending_app/features/sessions/data/repositories/session_repository.dart';
import 'package:smart_vending_app/features/sessions/data/services/session_cart_realtime_service.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';
import 'package:smart_vending_app/features/wallet/presentation/providers/wallet_provider.dart';

class LiveTokenStorage extends TokenStorage {
  @override
  Future<String?> getAccessToken() async =>
      Platform.environment['DEBT_E2E_TOKEN'];
  @override
  Future<PendingTopUp> getOrCreateTopup(
    String userId,
    int amount,
    String? description,
  ) async => PendingTopUp(
    key: 'flutter-live-topup',
    amount: amount,
    description: description,
  );
  @override
  Future<void> clearTopup(String userId, String key) async {}
}

class LiveBackendStorage extends BackendConfigStorage {
  @override
  Future<String> getBaseUrl() async => Platform.environment['DEBT_E2E_URL']!;
}

Future<void> eventually(bool Function() condition) async {
  final end = DateTime.now().add(const Duration(seconds: 10));
  while (!condition()) {
    if (DateTime.now().isAfter(end)) {
      fail('Timed out waiting for authoritative Backend state');
    }
    await Future<void>.delayed(const Duration(milliseconds: 25));
  }
}

void main() {
  final url = Platform.environment['DEBT_E2E_URL'];
  final initialDebt = int.parse(
    Platform.environment['DEBT_E2E_DEBT'] ?? '10000',
  );
  final minimum = int.parse(
    Platform.environment['DEBT_E2E_MINIMUM'] ?? '20000',
  );
  final topupAmount = int.parse(
    Platform.environment['DEBT_E2E_TOPUP'] ?? '50000',
  );
  final balanceAfter = topupAmount - initialDebt;
  test(
    'Live Flutter repositories recover Pi settlement, repay once, reconnect and regain purchase eligibility',
    () async {
      final uri = Uri.parse(url!);
      expect(
        uri.host,
        '127.0.0.1',
        reason: 'This test may only contact its disposable loopback server',
      );
      final tokens = LiveTokenStorage();
      final storage = LiveBackendStorage();
      final api = ApiClient(
        tokenStorage: tokens,
        backendConfigStorage: storage,
      );
      final debts = DebtProvider(repository: DebtRepository(api: api));
      final walletRepo = WalletRepository(api: api);
      final wallet = WalletProvider(repo: walletRepo, topupStorage: tokens);
      final sessionRepo = SessionRepository(api: api);
      final socket = SessionCartRealtimeService(
        tokenStorage: tokens,
        backendConfigStorage: storage,
      );
      final sessions = SessionProvider(
        repo: sessionRepo,
        realtimeService: socket,
      );
      final sessionId = Platform.environment['DEBT_E2E_SESSION']!;
      final userId = Platform.environment['DEBT_E2E_USER']!;
      final cabinet = Platform.environment['DEBT_E2E_CABINET']!;
      try {
        await debts.refresh();
        expect(debts.error, isNull);
        expect(debts.summary!.outstandingDebtTotal, initialDebt);
        expect(debts.summary!.minimumBalance, minimum);
        expect(debts.summary!.requiredTopup, initialDebt + minimum);
        expect(debts.accepted, isTrue);
        expect(debts.purchaseBlocked, isTrue);
        await expectLater(
          sessions.requestUnlock(cabinet),
          throwsA(
            isA<AppException>().having(
              (error) => error.errorCode,
              'error code',
              'UNPAID_ORDER_EXISTS',
            ),
          ),
        );
        expect(sessions.currentSession, isNull);
        expect(
          sessions.unlockError!.details!['required_topup'],
          initialDebt + minimum,
        );

        sessions.watchTempCartForSession(sessionId);
        await sessions.loadLifecycleForSession(sessionId);
        await eventually(
          () =>
              socket.isConnected &&
              sessions.lifecycle?.debtOriginal == initialDebt,
        );
        expect(sessions.lifecycle!.paymentStatus, 'partially_paid');
        expect(sessions.lifecycle!.charged, 50000);
        expect(
          sessions.lifecycle!.isCompleted,
          isTrue,
        ); // Settled, still not paid.
        expect(sessions.lifecycle!.settlementState, 'SETTLED_WITH_DEBT');
        expect(sessions.lifecycle!.total, 50000 + initialDebt);
        expect(await wallet.topUp(userId, topupAmount), isTrue);
        expect(wallet.lastTopupDebtApplied, initialDebt);
        expect(wallet.lastTopupWalletBalance, balanceAfter);
        // Lost-response retry must replay the original wallet credit/allocation.
        final replay = await walletRepo.topUp(
          userId,
          amount: topupAmount,
          idempotencyKey: 'flutter-live-topup',
        );
        expect(replay.transaction.id, wallet.lastTopupId);
        expect(replay.wallet.balanceVnd, balanceAfter);
        await eventually(() => sessions.lifecycle?.paymentStatus == 'paid');
        expect(sessions.lifecycle!.charged, 50000);
        expect(sessions.lifecycle!.debtOriginal, initialDebt);
        expect(sessions.lifecycle!.debtRemaining, 0);

        socket.stop();
        sessions.watchTempCartForSession(sessionId);
        await eventually(() => socket.isConnected);
        await sessions.loadLifecycleForSession(sessionId);
        await debts.refresh();
        expect(debts.summary!.walletBalance, balanceAfter);
        expect(debts.summary!.requiredTopup, 0);
        expect(debts.summary!.purchaseEligible, isTrue);
        expect(debts.repayments.single.amount, initialDebt);
        expect(debts.repayments.single.topupId, wallet.lastTopupId);
        final restored = SessionProvider(repo: sessionRepo);
        restored.watchTempCartForSession(sessionId);
        await restored.loadLifecycleForSession(sessionId);
        expect(restored.lifecycle!.debtRemaining, 0);
        expect(restored.lifecycle!.debtOriginal, initialDebt);
        restored.dispose();
        final authorized = await sessionRepo.requestUnlock(cabinet);
        expect(authorized?.status, 'authorized');
      } finally {
        sessions.dispose();
        wallet.dispose();
        debts.dispose();
      }
    },
    skip: url == null
        ? 'Requires disposable Backend/Pi harness: scripts/validate_debt_management.py --flutter'
        : false,
  );
}
