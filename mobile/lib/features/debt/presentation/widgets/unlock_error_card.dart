import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'debt_summary_card.dart';

class UnlockErrorCard extends ConsumerWidget {
  const UnlockErrorCard({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final error = ref.watch(sessionProvider).unlockError;
    if (error == null) return const SizedBox.shrink();
    final details = error.details;
    const labels = {
      'debt_total': 'Dư nợ',
      'wallet_balance': 'Số dư ví',
      'minimum_balance': 'Số dư tối thiểu',
      'required_topup': 'Cần nạp thêm',
    };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text('Yêu cầu mở tủ chưa được chấp thuận'),
            Text(error.message),
            for (final entry in labels.entries)
              if (details?[entry.key] is int)
                Text(
                  '${entry.value}: ${formatVnd(details![entry.key] as int)}',
                ),
            Wrap(
              spacing: 8,
              children: [
                if (details?['terms_required'] == true ||
                    error.errorCode == 'TERMS_ACCEPTANCE_REQUIRED' ||
                    error.errorCode == 'TERMS_REQUIRED')
                  TextButton(
                    onPressed: () => context.push('/terms'),
                    child: const Text('Đọc và chấp thuận điều khoản'),
                  ),
                TextButton(
                  onPressed: () => context.push('/topup'),
                  child: const Text('Nạp tiền / Trả nợ'),
                ),
                TextButton(
                  onPressed: () => context.push('/debts'),
                  child: const Text('Xem công nợ'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
