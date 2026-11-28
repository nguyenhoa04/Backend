import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/settlement_receipt.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/orders/data/models/order_item_model.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';
import 'package:smart_vending_app/shared/presentation/product_visuals.dart';

/// Displays full order details including line items.
class OrderDetailScreen extends ConsumerStatefulWidget {
  final String orderId;

  const OrderDetailScreen({super.key, required this.orderId});

  @override
  ConsumerState<OrderDetailScreen> createState() => _OrderDetailScreenState();
}

class _OrderDetailScreenState extends ConsumerState<OrderDetailScreen> {
  late final NumberFormat _currencyFormat;
  late final DateFormat _dateTimeFormat;
  Timer? _refreshTimer;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,##0', 'vi_VN');
    _dateTimeFormat = AppVi.dateFormat('dd/MM/yyyy HH:mm');
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _load();
      _startAutoRefresh();
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    super.dispose();
  }

  Future<void> _load({bool refresh = false}) async {
    final orders = ref.read(orderProvider);
    if (refresh) {
      await orders.refreshOrder(widget.orderId);
    } else {
      await orders.loadOrder(
        widget.orderId,
        silent: orders.selectedOrder?.id == widget.orderId,
      );
    }
    if (!mounted) return;
    final userId = ref.read(authProvider).user?.id;
    if (userId != null) {
      await ref.read(walletProvider).loadWallet(userId, silent: refresh);
    }
  }

  Future<void> _pay(OrderModel order) async {
    final paid = await ref.read(orderProvider).payOrder(order.id);
    if (!mounted) return;
    final userId = ref.read(authProvider).user?.id;
    if (userId != null) {
      await ref.read(walletProvider).loadWallet(userId, silent: true);
    }
    if (!mounted || !paid) return;
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(const SnackBar(content: Text('Thanh toán thành công.')));
  }

  Future<void> _openTopUp() async {
    await context.push('/topup');
    if (!mounted) return;
    final userId = ref.read(authProvider).user?.id;
    if (userId != null) {
      await ref.read(walletProvider).loadWallet(userId, silent: true);
    }
    await _load(refresh: true);
  }

  void _startAutoRefresh() {
    _refreshTimer?.cancel();
    _refreshTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!mounted) {
        return;
      }
      _load(refresh: true);
    });
  }

  Color _statusColor(String status) {
    switch (status) {
      case 'completed':
        return Colors.green;
      case 'cancelled':
        return Colors.red;
      case 'confirmed':
        return Colors.blue;
      default:
        return Colors.orange;
    }
  }

  Color _paymentColor(String paymentStatus) {
    switch (paymentStatus) {
      case 'paid':
        return Colors.green;
      case 'refunded':
        return Colors.blue;
      case 'failed':
        return Colors.red;
      default:
        return Colors.orange;
    }
  }

  String _formatMoney(OrderModel order, double amount) {
    return '${_currencyFormat.format(amount)} ${AppVi.currencySymbol(order.currency)}';
  }

  String _formatQuantity(OrderItemModel item) {
    return '${AppVi.number(item.quantity)} sản phẩm';
  }

  @override
  Widget build(BuildContext context) {
    final orders = ref.watch(orderProvider);
    final wallet = ref.watch(walletProvider);
    final receipt = orders.selectedReceipt?.orderId == widget.orderId
        ? orders.selectedReceipt
        : null;
    final selectedOrder = orders.selectedOrder;
    final order = selectedOrder != null && selectedOrder.id == widget.orderId
        ? selectedOrder
        : null;

    return Scaffold(
      appBar: AppBar(
        title: Text(order?.orderCode ?? 'Chi tiết đơn hàng'),
        actions: [
          IconButton(
            onPressed: orders.isRefreshing ? null : () => _load(refresh: true),
            tooltip: 'Tải lại đơn hàng',
            icon: orders.isRefreshing
                ? const SizedBox(
                    height: 18,
                    width: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        child: orders.isLoading && !orders.hasLoaded
            ? const AppLoading(message: 'Đang tải đơn hàng...')
            : orders.error != null && order == null
            ? AppErrorView(message: orders.error!, onRetry: _load)
            : order == null
            ? const AppEmptyView(
                icon: Icons.receipt_long_outlined,
                message: 'Không tìm thấy đơn hàng.',
              )
            : RefreshIndicator(
                onRefresh: () => _load(refresh: true),
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    _OrderSummaryCard(
                      order: order,
                      statusColor: _statusColor(order.status),
                      paymentColor: _paymentColor(order.paymentStatus),
                      formatMoney: (amount) => _formatMoney(order, amount),
                      dateTimeFormat: _dateTimeFormat,
                    ),
                    if (receipt != null) SettlementReceipt(lifecycle: receipt),
                    if (receipt?.status == 'review_required' ||
                        receipt?.settlementState == 'REVIEW_REQUIRED') ...[
                      const SizedBox(height: 16),
                      const Text(
                        'Đơn hàng cần được xác minh trước khi thanh toán. Vui lòng liên hệ hỗ trợ.',
                      ),
                    ] else if (const {
                          'unpaid',
                          'partially_paid',
                          'failed',
                        }.contains(order.paymentStatus) &&
                        (order.paymentStatus == 'partially_paid' ||
                            receipt?.isDebtBacked == true ||
                            !orders.canRetryPayment(order))) ...[
                      const SizedBox(height: 16),
                      const Text(
                        'Thanh toán qua nạp ví / công nợ. Vui lòng xác nhận công nợ trước khi thử thanh toán.',
                      ),
                      OutlinedButton(
                        onPressed: _openTopUp,
                        child: const Text('Nạp tiền / Trả nợ'),
                      ),
                    ] else if (order.paymentStatus == 'unpaid' ||
                        order.paymentStatus == 'failed') ...[
                      const SizedBox(height: 16),
                      _PaymentActionCard(
                        order: order,
                        walletBalance: wallet.wallet?.balance,
                        isPaying: orders.isPaying,
                        paymentError: orders.paymentError,
                        formatMoney: (amount) => _formatMoney(order, amount),
                        onPay: () => _pay(order),
                        onTopUp: _openTopUp,
                      ),
                    ],
                    if (orders.error != null) ...[
                      const SizedBox(height: 16),
                      AppInlineMessage(message: orders.error!),
                    ],
                    const SizedBox(height: 24),
                    Text(
                      'Sản phẩm',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    if (order.items.isEmpty)
                      const AppEmptyView(
                        icon: Icons.shopping_basket_outlined,
                        message:
                            'Chưa có thông tin sản phẩm trong đơn hàng này.',
                      )
                    else
                      ...order.items.map(
                        (item) => Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: _OrderItemCard(
                            item: item,
                            quantityLabel: _formatQuantity(item),
                            lineTotalLabel: _formatMoney(order, item.lineTotal),
                            unitPriceLabel: _formatMoney(order, item.unitPrice),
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

class _PaymentActionCard extends StatelessWidget {
  final OrderModel order;
  final double? walletBalance;
  final bool isPaying;
  final String? paymentError;
  final String Function(double amount) formatMoney;
  final VoidCallback onPay;
  final VoidCallback onTopUp;

  const _PaymentActionCard({
    required this.order,
    required this.walletBalance,
    required this.isPaying,
    required this.paymentError,
    required this.formatMoney,
    required this.onPay,
    required this.onTopUp,
  });

  @override
  Widget build(BuildContext context) {
    final hasEnoughBalance =
        walletBalance != null && walletBalance! >= order.finalAmount;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              order.paymentStatus == 'failed'
                  ? 'Thử lại thanh toán'
                  : 'Thanh toán đơn hàng',
              style: Theme.of(
                context,
              ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 10),
            Text('Cần thanh toán: ${formatMoney(order.finalAmount)}'),
            Text(
              walletBalance == null
                  ? 'Đang tải số dư ví...'
                  : 'Số dư ví: ${formatMoney(walletBalance!)}',
            ),
            if (paymentError != null) ...[
              const SizedBox(height: 12),
              AppInlineMessage(message: paymentError!),
            ],
            const SizedBox(height: 16),
            FilledButton.icon(
              onPressed: isPaying || !hasEnoughBalance ? null : onPay,
              icon: isPaying
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.account_balance_wallet_outlined),
              label: Text(
                isPaying ? 'Đang thanh toán...' : 'Thanh toán bằng ví',
              ),
            ),
            if (!hasEnoughBalance) ...[
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: isPaying ? null : onTopUp,
                icon: const Icon(Icons.add_card_outlined),
                label: const Text('Nạp thêm tiền'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _OrderSummaryCard extends StatelessWidget {
  final OrderModel order;
  final Color statusColor;
  final Color paymentColor;
  final String Function(double amount) formatMoney;
  final DateFormat dateTimeFormat;

  const _OrderSummaryCard({
    required this.order,
    required this.statusColor,
    required this.paymentColor,
    required this.formatMoney,
    required this.dateTimeFormat,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              order.orderCode,
              style: Theme.of(
                context,
              ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _DetailPill(
                  label: AppVi.status(order.status),
                  color: statusColor,
                ),
                _DetailPill(
                  label: AppVi.status(order.paymentStatus),
                  color: paymentColor,
                ),
              ],
            ),
            const SizedBox(height: 20),
            _SummaryRow(
              label: 'Ngày tạo',
              value: dateTimeFormat.format(order.createdAt.toLocal()),
            ),
            _SummaryRow(
              label: 'Cập nhật',
              value: dateTimeFormat.format(order.updatedAt.toLocal()),
            ),
            _SummaryRow(
              label: 'Mã phiên mua sắm',
              value: order.sessionId ?? 'Chưa liên kết',
            ),
            _SummaryRow(
              label: 'Mã ví',
              value: order.walletId ?? 'Chưa liên kết',
            ),
            _SummaryRow(
              label: 'Tạm tính',
              value: formatMoney(order.subtotalAmount),
            ),
            _SummaryRow(
              label: 'Giảm giá',
              value: formatMoney(order.discountAmount),
            ),
            _SummaryRow(
              label: 'Tổng tiền cuối cùng',
              value: formatMoney(order.finalAmount),
              emphasize: true,
            ),
            if (order.refundedAmount > 0)
              _SummaryRow(
                label: 'Đã hoàn tiền',
                value: formatMoney(order.refundedAmount),
              ),
            if (order.note != null && order.note!.trim().isNotEmpty)
              _SummaryNote(note: order.note!.trim()),
          ],
        ),
      ),
    );
  }
}

class _OrderItemCard extends StatelessWidget {
  final OrderItemModel item;
  final String quantityLabel;
  final String lineTotalLabel;
  final String unitPriceLabel;

  const _OrderItemCard({
    required this.item,
    required this.quantityLabel,
    required this.lineTotalLabel,
    required this.unitPriceLabel,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final assetImage = ProductVisuals.assetImageForSku(item.skuSnapshot);
    final emoji = ProductVisuals.productEmojiForSku(item.skuSnapshot);
    final bgColor = ProductVisuals.backgroundForSku(
      item.skuSnapshot,
      theme.colorScheme.surfaceContainerHighest,
    );

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        item.productNameSnapshot,
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        'SKU: ${item.skuSnapshot}',
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 12),
                Container(
                  width: 72,
                  height: 72,
                  decoration: BoxDecoration(
                    color: bgColor,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  clipBehavior: Clip.antiAlias,
                  child: assetImage != null
                      ? Image.asset(assetImage, fit: BoxFit.contain)
                      : Center(
                          child: Text(
                            emoji ?? '📦',
                            style: const TextStyle(fontSize: 36),
                          ),
                        ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: _ItemMetric(label: 'Số lượng', value: quantityLabel),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _ItemMetric(label: 'Đơn giá', value: unitPriceLabel),
                ),
              ],
            ),
            const SizedBox(height: 12),
            _ItemMetric(label: 'Thành tiền', value: lineTotalLabel),
          ],
        ),
      ),
    );
  }
}

class _SummaryRow extends StatelessWidget {
  final String label;
  final String value;
  final bool emphasize;

  const _SummaryRow({
    required this.label,
    required this.value,
    this.emphasize = false,
  });

  @override
  Widget build(BuildContext context) {
    final valueStyle = emphasize
        ? Theme.of(
            context,
          ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold)
        : Theme.of(context).textTheme.bodyMedium;

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: Text(
              label,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Text(value, textAlign: TextAlign.right, style: valueStyle),
          ),
        ],
      ),
    );
  }
}

class _SummaryNote extends StatelessWidget {
  final String note;

  const _SummaryNote({required this.note});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(top: 16),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(16),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Ghi chú',
            style: Theme.of(context).textTheme.labelLarge?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 8),
          Text(note),
        ],
      ),
    );
  }
}

class _ItemMetric extends StatelessWidget {
  final String label;
  final String value;

  const _ItemMetric({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(14),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: Theme.of(context).textTheme.labelMedium?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            value,
            style: Theme.of(
              context,
            ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
          ),
        ],
      ),
    );
  }
}

class _DetailPill extends StatelessWidget {
  final String label;
  final Color color;

  const _DetailPill({required this.label, required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: Theme.of(context).textTheme.labelMedium?.copyWith(
          color: color,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}
