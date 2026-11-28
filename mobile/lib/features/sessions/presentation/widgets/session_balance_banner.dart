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
    final format = NumberFormat('#,##0', 'vi_VN');
    return Card(
      color: AppTheme.statusFailed.withValues(alpha: 0.08),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Số tiền cần nạp thêm: ${format.format(value.shortfallAmount)} đ',
              style: Theme.of(context).textTheme.titleLarge?.copyWith(
                color: AppTheme.statusFailed,
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 12),
            Text(
              'Số dư ví: ${value.walletBalance == null ? 'Chưa có thông tin' : '${format.format(value.walletBalance)} đ'}',
            ),
            Text('Tổng tiền giỏ hàng: ${format.format(value.cartTotal)} đ'),
            const SizedBox(height: 8),
            const Text(
              'Vui lòng nạp thêm tiền vào ví trước khi thanh toán. Trong khi mua sắm, bạn cũng có thể trả lại sản phẩm để giảm tổng tiền giỏ hàng.',
            ),
            TextButton(
              onPressed: onTopUp,
              child: const Text('Nạp tiền vào ví'),
            ),
          ],
        ),
      ),
    );
  }
}
