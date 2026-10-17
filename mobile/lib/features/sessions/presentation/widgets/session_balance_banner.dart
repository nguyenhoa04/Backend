import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:smart_vending_app/app/theme/app_theme.dart';
import '../../data/models/session_balance_model.dart';

class SessionBalanceBanner extends StatelessWidget {
  final SessionBalanceModel? balance;
  final VoidCallback onTopUp;
  const SessionBalanceBanner({
    super.key,
    required this.balance,
    required this.onTopUp,
  });

  @override
  Widget build(BuildContext context) {
    final value = balance;
    if (value == null || !value.insufficientBalance) {
      return const SizedBox.shrink();
    }
    final format = NumberFormat('#,##0', 'en_US');
    return Card(
      color: AppTheme.statusFailed.withValues(alpha: 0.08),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Additional Top-up Required: ${format.format(value.shortfallAmount)} VND',
              style: Theme.of(context).textTheme.titleLarge?.copyWith(
                color: AppTheme.statusFailed,
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 12),
            Text(
              'Wallet Balance: ${value.walletBalance == null ? 'Unavailable' : '${format.format(value.walletBalance)} VND'}',
            ),
            Text('Cart Total: ${format.format(value.cartTotal)} VND'),
            const SizedBox(height: 8),
            const Text(
              'Top up your wallet before payment. During shopping, you can also return items to reduce the cart total.',
            ),
            TextButton(onPressed: onTopUp, child: const Text('Top Up Wallet')),
          ],
        ),
      ),
    );
  }
}
