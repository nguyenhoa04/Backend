import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import '../../data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/debt_summary_card.dart';

/// Immutable original settlement amounts plus current outstanding debt.
class SettlementReceipt extends StatelessWidget {
  final SessionLifecycleModel lifecycle;
  const SettlementReceipt({super.key, required this.lifecycle});

  @override
  Widget build(BuildContext context) {
    final receipt = lifecycle;
    final review =
        receipt.status == 'review_required' ||
        receipt.settlementState == 'REVIEW_REQUIRED';
    if (receipt.total == null && !review) return const SizedBox.shrink();
    final status = review
        ? 'REVIEW_REQUIRED'
        : switch (receipt.paymentStatus) {
            'paid' => receipt.isCompleted ? 'PAID' : 'CHỜ XÁC NHẬN',
            'partially_paid' => 'PARTIALLY_PAID',
            'unpaid' => 'UNPAID',
            'failed' => 'PAYMENT_FAILED',
            _ => 'CHỜ XÁC NHẬN',
          };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Biên nhận • $status',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            if (review)
              const Text(
                'Giao dịch cần được xác minh. Chưa xác nhận thanh toán.',
              )
            else ...[
              if (receipt.total != null)
                Text('Tổng đơn hàng: ${formatVnd(receipt.total!)}'),
              if (receipt.charged != null)
                Text('Đã trừ ví lúc mua: ${formatVnd(receipt.charged!)}'),
              if (receipt.debtOriginal != null)
                Text(
                  'Nợ phát sinh lúc mua: ${formatVnd(receipt.debtOriginal!)}',
                ),
              if (receipt.debtRemaining != null)
                Text(
                  'Dư nợ hiện tại: ${formatVnd(receipt.debtRemaining!)}',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
              if (receipt.walletBalanceAfter != null)
                Text(
                  'Số dư ví sau lần mua: ${formatVnd(receipt.walletBalanceAfter!)}',
                ),
              if (receipt.isDebtBacked && (receipt.debtRemaining ?? 0) > 0) ...[
                const Text(
                  'Nạp tiền sẽ trả công nợ trước. Không thanh toán lại toàn bộ đơn hàng.',
                ),
                TextButton(
                  onPressed: () => context.push('/topup'),
                  child: const Text('Nạp tiền để trả nợ'),
                ),
              ],
              if (receipt.debtId != null)
                TextButton(
                  onPressed: () => context.push('/debts/${receipt.debtId}'),
                  child: const Text('Xem lịch sử trả nợ'),
                ),
            ],
          ],
        ),
      ),
    );
  }
}
