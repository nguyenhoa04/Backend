import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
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
    final confirmed = receipt.isCompleted && receipt.hasVerifiedDebtSettlement;
    final currentWallet = receipt.walletBalance;
    final wallet =
        currentWallet != null &&
            currentWallet.isFinite &&
            currentWallet == currentWallet.truncateToDouble()
        ? currentWallet.toInt()
        : receipt.walletBalanceAfter;
    String money(int amount) =>
        '${NumberFormat('#,##0', 'vi_VN').format(amount)} đ';
    final status = review
        ? 'CẦN XÁC MINH'
        : switch (receipt.paymentStatus) {
            'paid' => receipt.isCompleted ? 'ĐÃ THANH TOÁN' : 'CHỜ XÁC NHẬN',
            'partially_paid' => 'THANH TOÁN MỘT PHẦN',
            'unpaid' => 'CHƯA THANH TOÁN',
            'failed' => 'THANH TOÁN THẤT BẠI',
            _ => 'CHỜ XÁC NHẬN',
          };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              confirmed ? 'Đơn hàng đã được ghi nhận' : 'Biên nhận • $status',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            if (confirmed)
              Text(
                'Biên nhận • $status',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            if (review)
              const Text(
                'Giao dịch cần được xác minh. Chưa xác nhận thanh toán.',
              )
            else ...[
              if (receipt.total != null)
                Text('Tổng đơn hàng: ${formatVnd(receipt.total!)}'),
              if (receipt.paymentMethod == 'payos' &&
                  receipt.isCompleted &&
                  receipt.externalPaid == receipt.total)
                Text(
                  'Đã thanh toán qua PayOS: ${formatVnd(receipt.externalPaid!)}',
                ),
              if (receipt.charged != null && receipt.paymentMethod != 'payos')
                Text(
                  confirmed
                      ? 'Đã thanh toán: ${money(receipt.total! - receipt.debtRemaining!)}'
                      : 'Đã trừ ví lúc mua: ${formatVnd(receipt.charged!)}',
                ),
              if (receipt.debtOriginal != null)
                Text(
                  'Nợ phát sinh lúc mua: ${formatVnd(receipt.debtOriginal!)}',
                ),
              if (receipt.debtRemaining != null)
                Text(
                  confirmed
                      ? 'Công nợ còn lại: ${money(receipt.debtRemaining!)}'
                      : 'Dư nợ hiện tại: ${formatVnd(receipt.debtRemaining!)}',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
              if (confirmed
                  ? wallet != null
                  : receipt.walletBalanceAfter != null)
                Text(
                  confirmed
                      ? 'Số dư ví: ${money(wallet!)}'
                      : 'Số dư ví sau lần mua: ${formatVnd(receipt.walletBalanceAfter!)}',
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
