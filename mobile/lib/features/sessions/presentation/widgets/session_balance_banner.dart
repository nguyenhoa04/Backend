import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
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
    final format = NumberFormat.currency(
      locale: 'vi_VN',
      symbol: 'VND',
      decimalDigits: 0,
    );
    return Card(
      color: Theme.of(context).colorScheme.errorContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Số dư ví không đủ cho giỏ hàng tạm tính.'),
            Text(
              'Số dư ví: ${value.walletBalance == null ? 'Chưa có ví' : format.format(value.walletBalance)}',
            ),
            Text('Giỏ hàng tạm tính: ${format.format(value.cartTotal)}'),
            Text('Còn thiếu: ${format.format(value.shortfallAmount)}'),
            const Text(
              'Vui lòng trả lại sản phẩm hoặc nạp thêm tiền trước khi thanh toán.',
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
