import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_cart_item.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_product.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';
import 'package:smart_vending_app/shared/presentation/product_visuals.dart';

class DemoSessionScreen extends ConsumerStatefulWidget {
  const DemoSessionScreen({super.key});

  @override
  ConsumerState<DemoSessionScreen> createState() => _DemoSessionScreenState();
}

class _DemoSessionScreenState extends ConsumerState<DemoSessionScreen> {
  late final NumberFormat _currencyFormat;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,###', 'vi_VN');
  }

  Future<void> _startManualSession() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).startDemoSession(userId: userId);
  }

  Future<void> _loadNormalScenario() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).prepareNormalScenario(userId: userId);
  }

  Future<void> _loadPutBackScenario() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).preparePutBackScenario(userId: userId);
  }

  Future<void> _checkout() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    final result = await ref.read(demoProvider).checkout(userId: userId);
    if (result != null && mounted) {
      context.push('/demo/result');
    }
  }

  String _formatMoney(double amount) {
    return '${_currencyFormat.format(amount)} VND';
  }

  @override
  Widget build(BuildContext context) {
    final demo = ref.watch(demoProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Shopping Session Demo'),
        actions: [
          IconButton(
            onPressed: demo.isLoading
                ? null
                : () => context.push('/demo/history'),
            tooltip: 'Open order history',
            icon: const Icon(Icons.receipt_long_outlined),
          ),
        ],
      ),
      body: SafeArea(
        child: demo.isLoading && !demo.hasActiveSession && !demo.hasCartItems
            ? const AppLoading(message: 'Preparing demo session...')
            : ListView(
                padding: const EdgeInsets.all(24),
                children: [
                  _SessionHeaderCard(
                    sessionId: demo.session?.id,
                    scenarioLabel: demo.scenarioLabel,
                    cabinetCode: demo.session?.cabinetCode,
                    status: demo.session?.status,
                  ),
                  const SizedBox(height: 12),
                  const AppInlineMessage(
                    tone: AppInlineMessageTone.info,
                    message:
                        'Put Back removes an item before checkout. It must disappear from the final cart and it must not be charged.',
                  ),
                  const SizedBox(height: 12),
                  const AppInlineMessage(
                    tone: AppInlineMessageTone.info,
                    message:
                        'This screen uses the real backend. The app simulates unlock, door, and cart-ready device events internally so Raspberry Pi is not needed.',
                  ),
                  const SizedBox(height: 12),
                  const AppInlineMessage(
                    tone: AppInlineMessageTone.info,
                    message:
                        'Refund is different. Refund only happens after payment from the order history screen.',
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
                    'Quick setup',
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    children: [
                      _ActionChipButton(
                        label: 'Start Manual Session',
                        onPressed: demo.isLoading ? null : _startManualSession,
                      ),
                      _ActionChipButton(
                        label: 'Load Normal Purchase',
                        onPressed: demo.isLoading ? null : _loadNormalScenario,
                      ),
                      _ActionChipButton(
                        label: 'Load Put-Back Demo',
                        onPressed: demo.isLoading ? null : _loadPutBackScenario,
                      ),
                    ],
                  ),
                  const SizedBox(height: 24),
                  Text(
                    'Demo catalog',
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 12),
                  ...demo.catalog.map(
                    (product) => Padding(
                      padding: const EdgeInsets.only(bottom: 12),
                      child: _CatalogCard(
                        product: product,
                        priceLabel: _formatMoney(product.price),
                        isBusy: demo.isLoading || !demo.hasActiveSession,
                        onAdd: () => ref.read(demoProvider).addProduct(product),
                      ),
                    ),
                  ),
                  const SizedBox(height: 24),
                  Text(
                    'Live cart',
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 12),
                  if (!demo.hasCartItems)
                    const AppEmptyView(
                      icon: Icons.shopping_cart_outlined,
                      message:
                          'No items in the cart. Start a session, then add products or load a scenario.',
                    )
                  else
                    Card(
                      margin: EdgeInsets.zero,
                      child: Padding(
                        padding: const EdgeInsets.all(18),
                        child: Column(
                          children: demo.cartItems
                              .map(
                                (item) => Padding(
                                  padding: const EdgeInsets.only(bottom: 12),
                                  child: _CartItemTile(
                                    item: item,
                                    totalLabel: _formatMoney(item.totalPrice),
                                    onIncrease: () => ref
                                        .read(demoProvider)
                                        .increaseQuantity(item.product.id),
                                    onDecrease: () => ref
                                        .read(demoProvider)
                                        .decreaseQuantity(item.product.id),
                                    onPutBack: () => ref
                                        .read(demoProvider)
                                        .putBackItem(item.product.id),
                                  ),
                                ),
                              )
                              .toList(),
                        ),
                      ),
                    ),
                  const SizedBox(height: 24),
                  _SummaryCard(
                    itemCount: demo.cartItemCount,
                    totalLabel: _formatMoney(demo.cartTotal),
                    apiSteps: demo.purchaseApiSteps,
                  ),
                  const SizedBox(height: 16),
                  ElevatedButton.icon(
                    onPressed: demo.canCheckout ? _checkout : null,
                    icon: demo.isLoading
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.white,
                            ),
                          )
                        : const Icon(Icons.payment_outlined),
                    label: const Text('Finalize Cart and Pay'),
                  ),
                ],
              ),
      ),
    );
  }
}

class _SessionHeaderCard extends StatelessWidget {
  final String? sessionId;
  final String scenarioLabel;
  final String? cabinetCode;
  final String? status;

  const _SessionHeaderCard({
    required this.sessionId,
    required this.scenarioLabel,
    required this.cabinetCode,
    required this.status,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: const Color(0xFFEFF8F2),
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: const Color(0xFFD2EAD9)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Demo Mode Session',
            style: theme.textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            sessionId == null
                ? 'No active session yet.'
                : 'Session ID: $sessionId',
            style: theme.textTheme.bodyMedium,
          ),
          const SizedBox(height: 6),
          if (cabinetCode != null)
            Text(
              'Cabinet: $cabinetCode • Status: ${status ?? '-'}',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          if (cabinetCode != null) const SizedBox(height: 6),
          Text(
            'Scenario: $scenarioLabel',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }
}

class _ActionChipButton extends StatelessWidget {
  final String label;
  final VoidCallback? onPressed;

  const _ActionChipButton({required this.label, required this.onPressed});

  @override
  Widget build(BuildContext context) {
    return OutlinedButton(onPressed: onPressed, child: Text(label));
  }
}

class _CatalogCard extends StatelessWidget {
  final DemoProduct product;
  final String priceLabel;
  final bool isBusy;
  final VoidCallback onAdd;

  const _CatalogCard({
    required this.product,
    required this.priceLabel,
    required this.isBusy,
    required this.onAdd,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Row(
          children: [
            Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(
                color: ProductVisuals.backgroundForSku(
                  product.sku,
                  theme.colorScheme.primary.withValues(alpha: 0.1),
                ),
                borderRadius: BorderRadius.circular(16),
              ),
              child: Center(
                child: Text(
                  ProductVisuals.productEmojiForSku(product.sku) ?? '📦',
                  style: const TextStyle(fontSize: 30),
                ),
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    product.name,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    '${product.sku} • ${product.unitLabel}',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    priceLabel,
                    style: theme.textTheme.titleSmall?.copyWith(
                      color: theme.colorScheme.primary,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 12),
            ElevatedButton(
              onPressed: isBusy ? null : onAdd,
              child: const Text('Add'),
            ),
          ],
        ),
      ),
    );
  }
}

class _CartItemTile extends StatelessWidget {
  final DemoCartItem item;
  final String totalLabel;
  final VoidCallback onIncrease;
  final VoidCallback onDecrease;
  final VoidCallback onPutBack;

  const _CartItemTile({
    required this.item,
    required this.totalLabel,
    required this.onIncrease,
    required this.onDecrease,
    required this.onPutBack,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: theme.colorScheme.outlineVariant),
      ),
      child: Column(
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 44,
                height: 44,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: ProductVisuals.backgroundForSku(
                    item.product.sku,
                    theme.colorScheme.surfaceContainerHighest,
                  ),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(
                  ProductVisuals.productEmojiForSku(item.product.sku) ?? '📦',
                  style: const TextStyle(fontSize: 25),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      item.product.name,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${item.product.sku} • ${item.quantity} ${item.product.unitLabel}',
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
          const SizedBox(height: 12),
          Row(
            children: [
              IconButton(
                onPressed: onDecrease,
                icon: const Icon(Icons.remove_circle_outline),
              ),
              Text(
                '${item.quantity}',
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              IconButton(
                onPressed: onIncrease,
                icon: const Icon(Icons.add_circle_outline),
              ),
              const Spacer(),
              TextButton.icon(
                onPressed: onPutBack,
                icon: const Icon(Icons.undo_outlined),
                label: const Text('Put Back'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _SummaryCard extends StatelessWidget {
  final int itemCount;
  final String totalLabel;
  final List<String> apiSteps;

  const _SummaryCard({
    required this.itemCount,
    required this.totalLabel,
    required this.apiSteps,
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
            Text(
              'Final cart preview',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              'This exact cart will be sent to finalize-cart. Items removed with Put Back will not be charged.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: _StatTile(label: 'Items', value: '$itemCount'),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _StatTile(label: 'Total', value: totalLabel),
                ),
              ],
            ),
            const SizedBox(height: 16),
            Text(
              'Backend API order',
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            ...apiSteps.map(
              (step) => Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Row(
                  children: [
                    const Icon(Icons.arrow_right_alt, size: 18),
                    const SizedBox(width: 6),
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

class _StatTile extends StatelessWidget {
  final String label;
  final String value;

  const _StatTile({required this.label, required this.value});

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
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            value,
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }
}
