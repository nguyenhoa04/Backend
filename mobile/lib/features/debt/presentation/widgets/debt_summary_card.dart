import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:smart_vending_app/app/providers.dart';

String formatVnd(int amount) =>
    '${NumberFormat('#,###', 'vi_VN').format(amount)} VND';

/// All displayed eligibility and top-up amounts come from Backend REST data.
class DebtSummaryCard extends ConsumerWidget {
  const DebtSummaryCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(debtProvider);
    final summary = state.summary;
    if (summary == null) {
      if (state.error == null) return const SizedBox.shrink();
      return Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Chưa thể cập nhật thông tin công nợ.'),
              TextButton(
                onPressed: state.loading ? null : state.refresh,
                child: const Text('Tải lại'),
              ),
            ],
          ),
        ),
      );
    }
    // Existing debt remains collectible when new checkout debt is disabled.
    if (!summary.debtSettlementEnabled && summary.outstandingDebtTotal == 0) {
      return const SizedBox.shrink();
    }
    final blocked = state.purchaseBlocked;
    return Card(
      color: blocked ? Theme.of(context).colorScheme.errorContainer : null,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              blocked
                  ? 'Tạm thời chưa thể mua hàng'
                  : 'Công nợ và điều kiện mua hàng',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            Text('Dư nợ: ${formatVnd(summary.outstandingDebtTotal)}'),
            Text(
              'Số dư ví: ${summary.walletBalance == null ? 'Chưa xác minh' : formatVnd(summary.walletBalance!)}',
            ),
            Text('Số dư tối thiểu: ${formatVnd(summary.minimumBalance)}'),
            Text(
              'Cần nạp thêm: ${formatVnd(summary.requiredTopup)}',
              style: Theme.of(
                context,
              ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            Text(
              blocked
                  ? summary.termsAcceptanceRequired && !summary.termsAccepted
                        ? 'Vui lòng thanh toán dư nợ, nạp đủ số dư tối thiểu và chấp nhận điều khoản hiện hành để mở tủ. Bạn vẫn có thể đăng nhập và nạp tiền.'
                        : 'Vui lòng thanh toán dư nợ và nạp đủ số dư tối thiểu để mở tủ. Bạn vẫn có thể đăng nhập và nạp tiền.'
                  : summary.purchaseEligible
                  ? 'Bạn đủ điều kiện mua hàng.'
                  : 'Vui lòng kiểm tra điều kiện mua hàng.',
            ),
            if (state.error != null)
              const Text('Thông tin có thể đã cũ. Vui lòng tải lại.'),
            Wrap(
              spacing: 8,
              runSpacing: 4,
              children: [
                if (summary.requiredTopup > 0)
                  TextButton.icon(
                    onPressed: () => context.push('/topup'),
                    icon: const Icon(Icons.add_card),
                    label: const Text('Nạp tiền / Trả nợ'),
                  ),
                if (summary.termsAcceptanceRequired && !summary.termsAccepted)
                  TextButton(
                    onPressed: () => context.push('/terms'),
                    child: const Text('Chấp nhận điều khoản'),
                  ),
                TextButton(
                  onPressed: () => context.push('/debts'),
                  child: const Text('Chi tiết công nợ'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
