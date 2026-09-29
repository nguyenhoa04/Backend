import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

/// Shows a list of the user's orders.
class OrderHistoryScreen extends ConsumerStatefulWidget {
  const OrderHistoryScreen({super.key});

  @override
  ConsumerState<OrderHistoryScreen> createState() => _OrderHistoryScreenState();
}

class _OrderHistoryScreenState extends ConsumerState<OrderHistoryScreen> {
  late final NumberFormat _currencyFormat;
  late final DateFormat _dateFormat;
  Timer? _refreshTimer;
  bool _isRefreshInFlight = false;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,###', 'vi_VN');
    _dateFormat = DateFormat('dd/MM/yyyy HH:mm');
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
    final userId = ref.read(authProvider).user?.id;
    final orders = ref.read(orderProvider);

    if (refresh) {
      await orders.refreshOrders(userId: userId);
      return;
    }

    await orders.loadOrders(userId: userId);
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

  String _formatMoney(OrderModel order, double amount) {
    return '${_currencyFormat.format(amount)} ${order.currency}';
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final orders = ref.watch(orderProvider);
    final latestOrder = orders.orders.isNotEmpty ? orders.orders.first : null;

    return Scaffold(
      appBar: AppBar(
        title: const Text('Order History'),
        actions: [
          IconButton(
            onPressed: orders.isRefreshing ? null : () => _load(refresh: true),
            tooltip: 'Refresh orders',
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
        child: auth.user == null
            ? const AppEmptyView(
                icon: Icons.lock_outline,
                message: 'Log in to view order history.',
              )
            : orders.isLoading && !orders.hasLoaded
            ? const AppLoading(message: 'Loading orders...')
            : orders.error != null && !orders.hasOrders
            ? AppErrorView(message: orders.error!, onRetry: _load)
            : RefreshIndicator(
                onRefresh: () => _load(refresh: true),
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    if (latestOrder != null)
                      _LatestOrderCard(
                        order: latestOrder,
                        dateLabel: _dateFormat.format(
                          latestOrder.createdAt.toLocal(),
                        ),
                        totalLabel: _formatMoney(
                          latestOrder,
                          latestOrder.finalAmount,
                        ),
                        paymentColor: _paymentColor(latestOrder.paymentStatus),
                        onTap: () => context.push('/orders/${latestOrder.id}'),
                      )
                    else
                      const AppEmptyView(
                        icon: Icons.receipt_long_outlined,
                        message: 'No orders yet.',
                      ),
                    if (orders.error != null && orders.hasOrders) ...[
                      const SizedBox(height: 16),
                      AppInlineMessage(message: orders.error!),
                    ],
                    if (orders.hasOrders) ...[
                      const SizedBox(height: 24),
                      Text(
                        'All orders',
                        style: Theme.of(context).textTheme.titleLarge?.copyWith(
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      const SizedBox(height: 12),
                      ...orders.orders.map(
                        (order) => Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: _OrderListTile(
                            order: order,
                            paymentColor: _paymentColor(order.paymentStatus),
                            statusColor: _statusColor(order.status),
                            totalLabel: _formatMoney(order, order.finalAmount),
                            dateLabel: _dateFormat.format(
                              order.createdAt.toLocal(),
                            ),
                            onTap: () {
                              ref.read(orderProvider).selectOrder(order);
                              context.push('/orders/${order.id}');
                            },
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
      ),
    );
  }
}

class _LatestOrderCard extends StatelessWidget {
  final OrderModel order;
  final String dateLabel;
  final String totalLabel;
  final Color paymentColor;
  final VoidCallback onTap;

  const _LatestOrderCard({
    required this.order,
    required this.dateLabel,
    required this.totalLabel,
    required this.paymentColor,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Latest order',
                style: theme.textTheme.labelLarge?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                order.orderCode,
                style: theme.textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                dateLabel,
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 16),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  _StatusPill(
                    label: order.status.toUpperCase(),
                    color: theme.colorScheme.primary,
                  ),
                  _StatusPill(
                    label: order.paymentStatus.toUpperCase(),
                    color: paymentColor,
                  ),
                ],
              ),
              const SizedBox(height: 16),
              Text(
                totalLabel,
                style: theme.textTheme.titleLarge?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _OrderListTile extends StatelessWidget {
  final OrderModel order;
  final Color paymentColor;
  final Color statusColor;
  final String totalLabel;
  final String dateLabel;
  final VoidCallback onTap;

  const _OrderListTile({
    required this.order,
    required this.paymentColor,
    required this.statusColor,
    required this.totalLabel,
    required this.dateLabel,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Material(
      color: theme.colorScheme.surface,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(
            children: [
              CircleAvatar(
                backgroundColor: paymentColor.withValues(alpha: 0.15),
                child: Icon(Icons.receipt_long_outlined, color: paymentColor),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      order.orderCode,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      dateLabel,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        _StatusPill(
                          label: order.status.toUpperCase(),
                          color: statusColor,
                        ),
                        _StatusPill(
                          label: order.paymentStatus.toUpperCase(),
                          color: paymentColor,
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 12),
              Text(
                totalLabel,
                style: theme.textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _StatusPill extends StatelessWidget {
  final String label;
  final Color color;

  const _StatusPill({required this.label, required this.color});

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
