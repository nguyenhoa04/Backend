import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/debt_summary_card.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

/// Displays wallet balance, a top-up CTA, and transaction history.
class WalletScreen extends ConsumerStatefulWidget {
  const WalletScreen({super.key});

  @override
  ConsumerState<WalletScreen> createState() => _WalletScreenState();
}

class _WalletScreenState extends ConsumerState<WalletScreen> {
  Timer? _refreshTimer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        _load();
        _startAutoRefresh();
      }
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    super.dispose();
  }

  void _load() {
    final userId = ref.read(authProvider).user?.id;
    if (userId != null) {
      ref.read(walletProvider).loadWallet(userId);
      ref.read(debtProvider).refresh();
    }
  }

  void _refreshSilently() {
    final userId = ref.read(authProvider).user?.id;
    if (userId != null) {
      ref.read(walletProvider).loadWallet(userId, silent: true);
      ref.read(debtProvider).refresh();
    }
  }

  void _startAutoRefresh() {
    _refreshTimer?.cancel();
    _refreshTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!mounted) {
        return;
      }
      _refreshSilently();
    });
  }

  @override
  Widget build(BuildContext context) {
    final wp = ref.watch(walletProvider);
    final theme = Theme.of(context);
    final currencyFmt = NumberFormat('#,##0', 'vi_VN');

    return Scaffold(
      appBar: AppBar(title: const Text('Ví của tôi')),
      body: wp.isLoading
          ? const AppLoading(message: 'Đang tải ví…')
          : wp.error != null
          ? AppErrorView(message: wp.error!, onRetry: _load)
          : wp.wallet == null
          ? AppErrorView(
              message: 'Chưa có ví. Chạm để tạo ví.',
              onRetry: () {
                final userId = ref.read(authProvider).user?.id;
                if (userId != null) {
                  ref.read(walletProvider).ensureWallet(userId);
                }
              },
            )
          : RefreshIndicator(
              onRefresh: () async => _load(),
              child: ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.all(16),
                children: [
                  // ── Balance card ──────────────────────
                  _BalanceCard(
                    balance: wp.wallet!.balance,
                    currency: wp.wallet!.currency,
                    currencyFmt: currencyFmt,
                    onTopUp: () async {
                      await context.push('/topup');
                      // Reload after returning from top-up.
                      _load();
                    },
                  ),
                  const SizedBox(height: 24),

                  const DebtSummaryCard(),
                  const SizedBox(height: 16),
                  // ── Transaction list ──────────────────
                  Row(
                    children: [
                      Text(
                        'Lịch sử giao dịch',
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const Spacer(),
                      Text(
                        '${AppVi.number(wp.transactions.length)} giao dịch',
                        style: theme.textTheme.bodySmall,
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  if (wp.transactions.isEmpty)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 48),
                      child: Center(
                        child: Column(
                          children: [
                            Icon(
                              Icons.receipt_long_outlined,
                              size: 48,
                              color: Colors.grey.shade400,
                            ),
                            const SizedBox(height: 8),
                            Text(
                              'Chưa có giao dịch.',
                              style: TextStyle(color: Colors.grey.shade500),
                            ),
                          ],
                        ),
                      ),
                    )
                  else
                    ...wp.transactions.map(
                      (tx) => _TransactionTile(
                        tx: tx,
                        currency: wp.wallet!.currency,
                        currencyFmt: currencyFmt,
                      ),
                    ),
                ],
              ),
            ),
    );
  }
}

// ═══════════════════════════════════════════════════════════════════
//  Private widgets
// ═══════════════════════════════════════════════════════════════════

class _BalanceCard extends StatelessWidget {
  final double balance;
  final String currency;
  final NumberFormat currencyFmt;
  final VoidCallback onTopUp;

  const _BalanceCard({
    required this.balance,
    required this.currency,
    required this.currencyFmt,
    required this.onTopUp,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
      elevation: 3,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(vertical: 28, horizontal: 24),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(20),
          gradient: LinearGradient(
            colors: [
              theme.colorScheme.primary,
              theme.colorScheme.primary.withValues(alpha: 0.75),
            ],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Số dư khả dụng',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: Colors.white70,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              '${currencyFmt.format(balance)} ${AppVi.currencySymbol(currency)}',
              style: theme.textTheme.headlineMedium?.copyWith(
                fontWeight: FontWeight.bold,
                color: Colors.white,
              ),
            ),
            const SizedBox(height: 20),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                onPressed: onTopUp,
                style: ElevatedButton.styleFrom(
                  backgroundColor: Colors.white,
                  foregroundColor: theme.colorScheme.primary,
                ),
                icon: const Icon(Icons.add_circle_outline),
                label: const Text('Nạp tiền'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TransactionTile extends StatelessWidget {
  final WalletTransactionModel tx;
  final String currency;
  final NumberFormat currencyFmt;

  const _TransactionTile({
    required this.tx,
    required this.currency,
    required this.currencyFmt,
  });

  ({IconData icon, Color color, String sign}) _txMeta() {
    if (tx.direction == 'credit') {
      return (
        icon: Icons.arrow_downward_rounded,
        color: Colors.green,
        sign: '+',
      );
    }
    if (tx.direction == 'debit') {
      return (icon: Icons.arrow_upward_rounded, color: Colors.red, sign: '-');
    }
    switch (tx.transactionType) {
      case 'topup':
        return (
          icon: Icons.arrow_downward_rounded,
          color: Colors.green,
          sign: '+',
        );
      case 'refund':
        return (icon: Icons.replay_rounded, color: Colors.blue, sign: '+');
      case 'purchase':
      case 'debit':
      case 'debt_repayment':
        return (icon: Icons.arrow_upward_rounded, color: Colors.red, sign: '-');
      default:
        return (icon: Icons.swap_horiz_rounded, color: Colors.orange, sign: '');
    }
  }

  @override
  Widget build(BuildContext context) {
    final meta = _txMeta();
    final theme = Theme.of(context);
    final dateFmt = AppVi.dateFormat('dd MMM yyyy, HH:mm');

    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 14),
        child: Row(
          children: [
            // Icon
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(
                color: meta.color.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Icon(meta.icon, color: meta.color, size: 22),
            ),
            const SizedBox(width: 12),

            // Details
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    AppVi.transactionDescription(
                      tx.description,
                      tx.transactionType,
                    ),
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w500,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  const SizedBox(height: 2),
                  Text(
                    dateFmt.format(tx.createdAt.toLocal()),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: Colors.grey.shade500,
                    ),
                  ),
                ],
              ),
            ),

            // Amount
            Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(
                  '${meta.sign}${currencyFmt.format(tx.amount)} ${AppVi.currencySymbol(currency)}',
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: meta.color,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  '${AppVi.status(tx.direction ?? tx.status)} | ${currencyFmt.format(tx.balanceBefore)} -> ${currencyFmt.format(tx.balanceAfter)}',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: Colors.grey.shade500,
                    fontSize: 11,
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
