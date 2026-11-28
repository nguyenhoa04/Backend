import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_cart_item.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';

class DemoResultScreen extends ConsumerWidget {
  const DemoResultScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final demo = ref.watch(demoProvider);
    final result = demo.checkoutResult;
    final currencyFormat = NumberFormat('#,##0', 'vi_VN');

    String formatMoney(double amount) {
      return '${currencyFormat.format(amount)} đ';
    }

    if (result == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Kết quả thanh toán')),
        body: const SafeArea(
          child: AppEmptyView(
            icon: Icons.receipt_long_outlined,
            message: 'Chưa có giao dịch thử nghiệm hoàn tất.',
          ),
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(title: const Text('Kết quả thanh toán')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            _ResultHero(
              orderCode: result.order.orderCode,
              sessionId: result.session.id,
              totalLabel: formatMoney(result.order.totalAmount),
              walletLabel: formatMoney(result.walletBalanceAfterPayment),
            ),
            const SizedBox(height: 12),
            const AppInlineMessage(
              tone: AppInlineMessageTone.success,
              message:
                  'Thanh toán thành công cho giỏ hàng cuối cùng. Sản phẩm đã trả lại không nằm trong danh sách dưới đây.',
            ),
            if (demo.infoMessage != null) ...[
              const SizedBox(height: 12),
              AppInlineMessage(
                tone: AppInlineMessageTone.info,
                message: demo.infoMessage!,
              ),
            ],
            const SizedBox(height: 24),
            Text(
              'Sản phẩm đã thanh toán',
              style: Theme.of(
                context,
              ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 12),
            Card(
              margin: EdgeInsets.zero,
              child: Padding(
                padding: const EdgeInsets.all(18),
                child: Column(
                  children: result.chargedItems
                      .map(
                        (item) => Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: _ChargedItemTile(
                            item: item,
                            totalLabel: formatMoney(item.totalPrice),
                          ),
                        ),
                      )
                      .toList(),
                ),
              ),
            ),
            const SizedBox(height: 24),
            _ApiStepsCard(steps: demo.purchaseApiSteps),
            const SizedBox(height: 24),
            Wrap(
              spacing: 12,
              runSpacing: 12,
              children: [
                ElevatedButton.icon(
                  onPressed: () => context.push('/demo/history'),
                  icon: const Icon(Icons.history),
                  label: const Text('Lịch sử đơn hàng'),
                ),
                OutlinedButton.icon(
                  onPressed: () => context.push('/demo/session'),
                  icon: const Icon(Icons.shopping_cart_checkout_outlined),
                  label: const Text('Tiếp tục mua sắm'),
                ),
                OutlinedButton.icon(
                  onPressed: () => context.go('/demo'),
                  icon: const Icon(Icons.home_outlined),
                  label: const Text('Trang thử nghiệm'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _ResultHero extends StatelessWidget {
  final String orderCode;
  final String sessionId;
  final String totalLabel;
  final String walletLabel;

  const _ResultHero({
    required this.orderCode,
    required this.sessionId,
    required this.totalLabel,
    required this.walletLabel,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(22),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [Color(0xFF1B9E5B), Color(0xFF106E64)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(24),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.18),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: const Icon(
                  Icons.check_circle_outline,
                  color: Colors.white,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  'Thanh toán thành công',
                  style: theme.textTheme.headlineSmall?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          Text(
            orderCode,
            style: theme.textTheme.titleLarge?.copyWith(
              color: Colors.white,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            'Phiên $sessionId',
            style: theme.textTheme.bodyMedium?.copyWith(color: Colors.white70),
          ),
          const SizedBox(height: 18),
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              _MetricPill(label: 'Đã thanh toán', value: totalLabel),
              _MetricPill(label: 'Số dư ví sau thanh toán', value: walletLabel),
            ],
          ),
        ],
      ),
    );
  }
}

class _MetricPill extends StatelessWidget {
  final String label;
  final String value;

  const _MetricPill({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(18),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: const TextStyle(
              color: Colors.white70,
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            value,
            style: const TextStyle(
              color: Colors.white,
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }
}

class _ChargedItemTile extends StatelessWidget {
  final DemoCartItem item;
  final String totalLabel;

  const _ChargedItemTile({required this.item, required this.totalLabel});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: theme.colorScheme.outlineVariant),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.product.name,
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  '${item.product.sku} • Số lượng ${item.quantity}',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ),
          Text(
            totalLabel,
            style: theme.textTheme.titleSmall?.copyWith(
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }
}

class _ApiStepsCard extends StatelessWidget {
  final List<String> steps;

  const _ApiStepsCard({required this.steps});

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
            Text(
              'Thứ tự yêu cầu đến máy chủ',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              'Dùng trình tự này để trình bày quy trình của đề tài.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 14),
            ...steps.map(
              (step) => Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Row(
                  children: [
                    const Icon(Icons.arrow_right_alt, size: 18),
                    const SizedBox(width: 8),
                    Expanded(child: Text(step)),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
