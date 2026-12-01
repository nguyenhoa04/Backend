import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';
import 'package:smart_vending_app/features/wallet/presentation/providers/payos_topup_provider.dart';
import 'auth_backend_contract_live_test.dart'
    show ContractTokens, ContractBackend;
import 'payos_wallet_topup_test.dart' show MemoryFundingStorage;

void main() {
  final base = Platform.environment['PAYOS_TOPUP_E2E_URL'];
  test(
    'Flutter HTTP -> signed local payOS QR -> webhook -> exactly one wallet credit',
    () async {
      expect(Uri.parse(base!).host, '127.0.0.1');
      expect(Uri.parse(base).port, isNot(18000));
      final sandbox = Platform.environment['PAYOS_TOPUP_E2E_SANDBOX']!;
      expect(Uri.parse(sandbox).host, '127.0.0.1');
      final owner = Platform.environment['PAYOS_TOPUP_E2E_USER']!;
      final tokens = ContractTokens()
        ..access = Platform.environment['PAYOS_TOPUP_E2E_TOKEN'];
      final api = ApiClient(
        tokenStorage: tokens,
        backendConfigStorage: ContractBackend(base),
      );
      final marker = (await api.get('/_test/wallet-funding')).data;
      expect(marker['test_only'], isTrue);
      expect(
        marker['instance'],
        Platform.environment['PAYOS_TOPUP_E2E_INSTANCE'],
      );
      final repository = WalletRepository(api: api);
      final storage = MemoryFundingStorage();
      final controller = PayosTopupProvider(
        repository: repository,
        storage: storage,
        userId: owner,
      );
      final http = Dio();
      try {
        expect((await repository.getWallet(owner)).balanceVnd, 0);
        await controller.create(owner, 100000);
        expect(controller.error, isNull);
        final funding = controller.current!;
        expect(funding.credited, isFalse);
        expect(funding.qrCode, startsWith('SANDBOX'));
        expect((await repository.getWallet(owner)).balanceVnd, 0);
        final backendPending = await repository.pendingPayosTopup();
        expect(backendPending!.id, funding.id);
        // Only the local simulator transfers synthetic funds. Its returned body
        // is signed by the same real SDK crypto implementation used by Backend.
        final code = (await api.get(
          '/wallets/me/topups/payos/${funding.id}',
        )).data['payos_order_code'];
        final transfer = await http.post(
          '$sandbox/sandbox/payment-requests/$code/pay',
        );
        for (var index = 0; index < 2; index++) {
          final ack = await http.post(
            '$base/api/v1/payments/payos/webhook',
            data: transfer.data,
          );
          expect(ack.data['success'], isTrue);
        }
        await controller.refresh(owner);
        expect(controller.error, isNull);
        expect(controller.current!.credited, isTrue);
        expect(controller.current!.walletBalanceAfter, 100000);
        expect(controller.current!.debtApplied, 0);
        expect(storage.records, isEmpty);
        final wallet = await repository.getWallet(owner);
        expect(wallet.balanceVnd, 100000);
        final transactions = await repository.getTransactions(wallet.id);
        expect(transactions, hasLength(1));
        expect(transactions.single.transactionType, 'topup');
        expect(transactions.single.amountVnd, 100000);
        await controller.refresh(owner);
        expect((await repository.getWallet(owner)).balanceVnd, 100000);
      } finally {
        controller.dispose();
        http.close(force: true);
      }
    },
    skip: base == null
        ? 'Requires scripts/test_payos_wallet_flutter_http.py; never uses operator runtime'
        : false,
  );
}
