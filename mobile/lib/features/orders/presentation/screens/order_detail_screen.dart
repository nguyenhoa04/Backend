import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/orders/data/models/order_item_model.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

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
  bool _isRefreshInFlight = false;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,###', 'vi_VN');
    _dateTimeFormat = DateFormat('dd/MM/yyyy HH:mm');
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
      return;
    }

    await orders.loadOrder(widget.orderId);
  }

  void _startAutoRefresh() {
    _refreshTimer?.cancel();
    _refreshTimer = Timer.periodic(const Duration(seconds: 5), (_) async {
      // Skip this tick if the previous refresh is still in flight.
      if (!mounted || _isRefreshInFlight) {
        return;
      }
      _isRefreshInFlight = true;
      try {
        await _load(refresh: true);
      } finally {
        _isRefreshInFlight = false;
      }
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
    return '${_currencyFormat.format(amount)} ${order.currency}';
  }

  String _formatQuantity(OrderItemModel item) {
    return item.quantity == 1 ? '1 item' : '${item.quantity} items';
  }

  @override
  Widget build(BuildContext context) {
    final orders = ref.watch(orderProvider);
    final selectedOrder = orders.selectedOrder;
    final order = selectedOrder != null && selectedOrder.id == widget.orderId
        ? selectedOrder
        : null;

    return Scaffold(
      appBar: AppBar(
        title: Text(order?.orderCode ?? 'Order Detail'),
        actions: [
          IconButton(
            onPressed: orders.isRefreshing ? null : () => _load(refresh: true),
            tooltip: 'Refresh order',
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
            ? const AppLoading(message: 'Loading order...')
            : orders.error != null && order == null
            ? AppErrorView(message: orders.error!, onRetry: _load)
            : order == null
            ? const AppEmptyView(
                icon: Icons.receipt_long_outlined,
                message: 'Order not found.',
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
                    if (orders.error != null) ...[
                      const SizedBox(height: 16),
                      AppInlineMessage(message: orders.error!),
                    ],
                    const SizedBox(height: 24),
                    Text(
                      'Items',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    if (order.items.isEmpty)
                      const AppEmptyView(
                        icon: Icons.shopping_basket_outlined,
                        message: 'No line items were returned for this order.',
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
                  label: order.status.toUpperCase(),
                  color: statusColor,
                ),
                _DetailPill(
                  label: order.paymentStatus.toUpperCase(),
                  color: paymentColor,
                ),
              ],
            ),
            const SizedBox(height: 20),
            _SummaryRow(
              label: 'Created',
              value: dateTimeFormat.format(order.createdAt.toLocal()),
            ),
            _SummaryRow(
              label: 'Updated',
              value: dateTimeFormat.format(order.updatedAt.toLocal()),
            ),
            _SummaryRow(
              label: 'Session ID',
              value: order.sessionId ?? 'Not linked',
            ),
            _SummaryRow(
              label: 'Wallet ID',
              value: order.walletId ?? 'Not linked',
            ),
            _SummaryRow(
              label: 'Subtotal',
              value: formatMoney(order.subtotalAmount),
            ),
            _SummaryRow(
              label: 'Discount',
              value: formatMoney(order.discountAmount),
            ),
            _SummaryRow(
              label: 'Final total',
              value: formatMoney(order.finalAmount),
              emphasize: true,
            ),
            if (order.refundedAmount > 0)
              _SummaryRow(
                label: 'Refunded',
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

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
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
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: _ItemMetric(label: 'Quantity', value: quantityLabel),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _ItemMetric(
                    label: 'Unit price',
                    value: unitPriceLabel,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            _ItemMetric(label: 'Line total', value: lineTotalLabel),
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
            'Note',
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
