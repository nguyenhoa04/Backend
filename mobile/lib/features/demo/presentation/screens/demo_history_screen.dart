import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_order.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class DemoHistoryScreen extends ConsumerStatefulWidget {
  const DemoHistoryScreen({super.key});

  @override
  ConsumerState<DemoHistoryScreen> createState() => _DemoHistoryScreenState();
}

class _DemoHistoryScreenState extends ConsumerState<DemoHistoryScreen> {
  late final NumberFormat _currencyFormat;
  late final DateFormat _dateFormat;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,##0', 'vi_VN');
    _dateFormat = AppVi.dateFormat('dd/MM/yyyy HH:mm');
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  Future<void> _load() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).loadHistory(userId: userId);
  }

  Future<void> _refund(String orderId) async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).refundOrder(userId: userId, orderId: orderId);
  }

  String _formatMoney(double? amount) {
    final value = amount ?? 0;
    return '${_currencyFormat.format(value)} đ';
  }

  Color _paymentColor(String paymentStatus) {
    switch (paymentStatus) {
      case 'paid':
        return Colors.green;
      case 'refunded':
        return Colors.blue;
      default:
        return Colors.orange;
    }
  }

  @override
  Widget build(BuildContext context) {
    final demo = ref.watch(demoProvider);
    final canRefund = ref.watch(authProvider).user?.isAdmin == true;

    return Scaffold(
      appBar: AppBar(
        title: const Text('Thử nghiệm hoàn tiền'),
        actions: [
          IconButton(
            onPressed: demo.isLoading ? null : _load,
            tooltip: 'Tải lại lịch sử',
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        child: demo.isLoading && !demo.hasLoaded
            ? const AppLoading(message: 'Đang tải thử nghiệm hoàn tiền...')
            : RefreshIndicator(
                onRefresh: _load,
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    _WalletHeader(
                      walletLabel: _formatMoney(demo.walletBalance),
                    ),
                    const SizedBox(height: 12),
                    const AppInlineMessage(
                      tone: AppInlineMessageTone.info,
                      message:
                          'Hoàn tiền cần tài khoản quản trị và chỉ áp dụng cho đơn đã thanh toán.',
                    ),
                    const SizedBox(height: 12),
                    const AppInlineMessage(
                      tone: AppInlineMessageTone.info,
                      message:
                          'Trả lại sản phẩm sẽ giảm giỏ hàng trước thanh toán; hoàn tiền chỉ áp dụng sau thanh toán.',
                    ),
                    if (demo.error != null) ...[
                      const SizedBox(height: 12),
                      AppInlineMessage(message: demo.error!),
                    ],
                    if (demo.infoMessage != null) ...[
                      const SizedBox(height: 12),
                      AppInlineMessage(
                        tone: AppInlineMessageTone.success,
                        message: demo.infoMessage!,
                      ),
                    ],
                    const SizedBox(height: 24),
                    Text(
                      'Thứ tự yêu cầu hoàn tiền',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    Card(
                      margin: EdgeInsets.zero,
                      child: Padding(
                        padding: const EdgeInsets.all(18),
                        child: Column(
                          children: demo.refundApiSteps
                              .map(
                                (step) => Padding(
                                  padding: const EdgeInsets.only(bottom: 8),
                                  child: Row(
                                    children: [
                                      const Icon(
                                        Icons.arrow_right_alt,
                                        size: 18,
                                      ),
                                      const SizedBox(width: 8),
                                      Expanded(child: Text(step)),
                                    ],
                                  ),
                                ),
                              )
                              .toList(),
                        ),
                      ),
                    ),
                    const SizedBox(height: 24),
                    Text(
                      'Đơn đã thanh toán',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    if (demo.orderHistory.isEmpty)
                      const AppEmptyView(
                        icon: Icons.history,
                        message:
                            'Chưa có đơn thử nghiệm. Hãy hoàn tất một lần mua hàng rồi quay lại thử hoàn tiền.',
                      )
                    else
                      ...demo.orderHistory.map(
                        (order) => Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: _OrderCard(
                            order: order,
                            dateLabel: _dateFormat.format(order.createdAt),
                            amountLabel: _formatMoney(order.totalAmount),
                            paymentColor: _paymentColor(order.paymentStatus),
                            isLoading: demo.isLoading,
                            onRefund:
                                canRefund &&
                                    order.paymentStatus == 'paid' &&
                                    !order.refunded
                                ? () => _refund(order.id)
                                : null,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
      ),
    );
  }
}

class _WalletHeader extends StatelessWidget {
  final String walletLabel;

  const _WalletHeader({required this.walletLabel});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: const Color(0xFFF2F8F5),
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: const Color(0xFFD6E7DE)),
      ),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: theme.colorScheme.primary.withValues(alpha: 0.1),
              borderRadius: BorderRadius.circular(16),
            ),
            child: Icon(
              Icons.account_balance_wallet_outlined,
              color: theme.colorScheme.primary,
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Số dư ví thử nghiệm',
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  walletLabel,
                  style: theme.textTheme.titleLarge?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _OrderCard extends StatelessWidget {
  final DemoOrder order;
  final String dateLabel;
  final String amountLabel;
  final Color paymentColor;
  final bool isLoading;
  final VoidCallback? onRefund;

  const _OrderCard({
    required this.order,
    required this.dateLabel,
    required this.amountLabel,
    required this.paymentColor,
    required this.isLoading,
    required this.onRefund,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    order.orderCode,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 6,
                  ),
                  decoration: BoxDecoration(
                    color: paymentColor.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(999),
                  ),
                  child: Text(
                    AppVi.status(order.paymentStatus),
                    style: TextStyle(
                      color: paymentColor,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              '$dateLabel • ${order.items.length} dòng sản phẩm',
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 10),
            Text(
              amountLabel,
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 12),
            Text(
              order.paymentStatus == 'refunded'
                  ? 'Đã hoàn tiền.'
                  : 'Chỉ dùng hoàn tiền để điều chỉnh sau khi thanh toán.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 14),
            Align(
              alignment: Alignment.centerRight,
              child: ElevatedButton.icon(
                onPressed: isLoading ? null : onRefund,
                icon: const Icon(Icons.assignment_return_outlined),
                label: Text(
                  order.paymentStatus == 'refunded'
                      ? 'Đã hoàn tiền'
                      : 'Hoàn tiền',
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
