import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/app/providers.dart';
import '../../data/models/debt_models.dart';
import '../widgets/debt_summary_card.dart';

class DebtScreen extends ConsumerStatefulWidget {
  final String? debtId;
  const DebtScreen({super.key, this.debtId});
  @override
  ConsumerState<DebtScreen> createState() => _DebtScreenState();
}

class _DebtScreenState extends ConsumerState<DebtScreen> {
  DebtRecord? _detail;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _load();
    });
  }

  Future<void> _load() async {
    final provider = ref.read(debtProvider);
    await provider.refresh();
    if (widget.debtId != null) {
      final detail = await provider.loadDebt(widget.debtId!);
      if (mounted) setState(() => _detail = detail);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(debtProvider);
    final rows = widget.debtId == null
        ? state.debts
        : [if (_detail != null) _detail!];
    return Scaffold(
      appBar: AppBar(
        title: const Text('Công nợ và lịch sử trả nợ'),
        actions: [
          IconButton(
            onPressed: state.loading ? null : _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(16),
          children: [
            const DebtSummaryCard(),
            if (state.loading) const LinearProgressIndicator(),
            if (state.error != null) Text(state.error!),
            if (!state.loading && state.error == null && rows.isEmpty)
              const Text('Không có khoản nợ nào.'),
            ...rows.map(
              (debt) => Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text('Trạng thái: ${AppVi.debtStatus(debt.status)}'),
                      Text(
                        'Công nợ ban đầu: ${formatVnd(debt.originalAmount)}',
                      ),
                      Text(
                        'Còn phải trả: ${formatVnd(debt.remainingAmount)}',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      Text(
                        'Ngày phát sinh: ${AppVi.dateFormat('dd/MM/yyyy HH:mm').format(debt.createdAt.toLocal())}',
                      ),
                      if (debt.dueAt != null)
                        Text(
                          'Hạn trả: ${AppVi.dateFormat('dd/MM/yyyy').format(debt.dueAt!.toLocal())}',
                        ),
                      if (debt.writtenOffAt != null && debt.remainingAmount > 0)
                        const Text(
                          'Khoản nợ đã được ghi nhận xóa sổ nhưng vẫn cần thanh toán.',
                        ),
                      TextButton(
                        onPressed: () =>
                            context.push('/orders/${debt.orderId}'),
                        child: const Text('Xem đơn hàng'),
                      ),
                      if (widget.debtId == null)
                        TextButton(
                          onPressed: () => context.push('/debts/${debt.id}'),
                          child: const Text('Chi tiết khoản nợ'),
                        ),
                      const Text('Lịch sử phân bổ trả nợ'),
                      if (debt.repayments.isEmpty)
                        const Text('Chưa có lần trả nợ.'),
                      ...debt.repayments.map(
                        (repayment) => ListTile(
                          contentPadding: EdgeInsets.zero,
                          title: Text(formatVnd(repayment.amount)),
                          subtitle: Text(
                            '${AppVi.dateFormat('dd/MM/yyyy HH:mm').format(repayment.repaidAt.toLocal())}\nMã nạp: ${repayment.topupId ?? repayment.walletTransactionId}',
                          ),
                          isThreeLine: true,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
