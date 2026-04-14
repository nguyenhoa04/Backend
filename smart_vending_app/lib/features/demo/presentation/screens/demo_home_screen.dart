import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class DemoHomeScreen extends ConsumerStatefulWidget {
  const DemoHomeScreen({super.key});

  @override
  ConsumerState<DemoHomeScreen> createState() => _DemoHomeScreenState();
}

class _DemoHomeScreenState extends ConsumerState<DemoHomeScreen> {
  late final NumberFormat _currencyFormat;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,###', 'vi_VN');
    WidgetsBinding.instance.addPostFrameCallback((_) => _bootstrap());
  }

  Future<void> _bootstrap() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).bootstrap(userId: userId);
  }

  Future<void> _startManualFlow() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).startDemoSession(userId: userId);
    if (mounted) {
      context.push('/demo/session');
    }
  }

  Future<void> _loadNormalScenario() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).prepareNormalScenario(userId: userId);
    if (mounted) {
      context.push('/demo/session');
    }
  }

  Future<void> _loadPutBackScenario() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }
    await ref.read(demoProvider).preparePutBackScenario(userId: userId);
    if (mounted) {
      context.push('/demo/session');
    }
  }

  String _formatMoney(double? amount) {
    final value = amount ?? 0;
    return '${_currencyFormat.format(value)} VND';
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final demo = ref.watch(demoProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('Demo Flow')),
      body: SafeArea(
        child: auth.user == null
            ? const AppEmptyView(
                icon: Icons.lock_outline,
                message: 'Log in to open the Smart Grab-and-Go demo.',
              )
            : demo.isLoading && !demo.hasLoaded
            ? const AppLoading(message: 'Preparing demo data...')
            : RefreshIndicator(
                onRefresh: _bootstrap,
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    _HeroCard(
                      walletLabel: _formatMoney(demo.walletBalance),
                      orderCount: demo.orderHistory.length,
                      latestOrderCode: demo.orderHistory.isEmpty
                          ? null
                          : demo.orderHistory.first.orderCode,
                    ),
                    const SizedBox(height: 16),
                    const AppInlineMessage(
                      tone: AppInlineMessageTone.info,
                      message:
                          'Demo mode uses a Flutter cart UI plus real backend calls. Raspberry Pi is not required because the app simulates the required device events.',
                    ),
                    const SizedBox(height: 12),
                    const AppInlineMessage(
                      tone: AppInlineMessageTone.info,
                      message:
                          'Put Back removes an item before payment. Refund is only for an already-paid order.',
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
                      'Choose a demo path',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Manual Demo Session',
                      subtitle:
                          'Start a fresh session and add products manually from the demo catalog.',
                      icon: Icons.play_circle_outline,
                      steps: const [
                        'Start session',
                        'Add demo items',
                        'Finalize cart',
                        'Pay order',
                      ],
                      actionLabel: 'Start Manual Demo',
                      isBusy: demo.isLoading,
                      onPressed: _startManualFlow,
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Scenario 1: Normal Purchase',
                      subtitle:
                          'Preload a clean cart so you can show a standard successful checkout.',
                      icon: Icons.shopping_cart_checkout_outlined,
                      steps: demo.purchaseApiSteps,
                      actionLabel: 'Load Normal Purchase',
                      isBusy: demo.isLoading,
                      onPressed: _loadNormalScenario,
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Scenario 2: Put-Back Item',
                      subtitle:
                          'Preload extra items, then remove one before payment to prove the reduced final cart is charged.',
                      icon: Icons.remove_shopping_cart_outlined,
                      steps: demo.purchaseApiSteps,
                      actionLabel: 'Load Put-Back Demo',
                      isBusy: demo.isLoading,
                      onPressed: _loadPutBackScenario,
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Scenario 3: True Refund',
                      subtitle:
                          'Use order history after a successful payment and refund a paid order.',
                      icon: Icons.assignment_return_outlined,
                      steps: demo.refundApiSteps,
                      actionLabel: 'Open Refund Demo',
                      isBusy: false,
                      onPressed: () => context.push('/demo/history'),
                    ),
                    const SizedBox(height: 24),
                    OutlinedButton.icon(
                      onPressed: demo.checkoutResult == null
                          ? null
                          : () => context.push('/demo/result'),
                      icon: const Icon(Icons.receipt_long_outlined),
                      label: const Text('View Latest Payment Result'),
                    ),
                  ],
                ),
              ),
      ),
    );
  }
}

class _HeroCard extends StatelessWidget {
  final String walletLabel;
  final int orderCount;
  final String? latestOrderCode;

  const _HeroCard({
    required this.walletLabel,
    required this.orderCount,
    required this.latestOrderCode,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: [theme.colorScheme.primary, const Color(0xFF0E6D54)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(24),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.18),
              borderRadius: BorderRadius.circular(999),
            ),
            child: const Text(
              'DEMO MODE • NO RASPBERRY PI',
              style: TextStyle(
                color: Colors.white,
                fontWeight: FontWeight.w700,
                letterSpacing: 0.4,
              ),
            ),
          ),
          const SizedBox(height: 18),
          Text(
            'Smart Grab-and-Go graduation demo',
            style: theme.textTheme.headlineSmall?.copyWith(
              color: Colors.white,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            'Use Flutter to simulate cart changes while the app executes the real backend session, finalize-cart, payment, and refund flow.',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: Colors.white.withValues(alpha: 0.9),
            ),
          ),
          const SizedBox(height: 18),
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              _SummaryChip(label: 'Wallet', value: walletLabel),
              _SummaryChip(label: 'Orders', value: '$orderCount'),
              _SummaryChip(
                label: 'Latest',
                value: latestOrderCode ?? 'No orders yet',
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _SummaryChip extends StatelessWidget {
  final String label;
  final String value;

  const _SummaryChip({required this.label, required this.value});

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
        mainAxisSize: MainAxisSize.min,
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

class _ScenarioCard extends StatelessWidget {
  final String title;
  final String subtitle;
  final IconData icon;
  final List<String> steps;
  final String actionLabel;
  final bool isBusy;
  final VoidCallback onPressed;

  const _ScenarioCard({
    required this.title,
    required this.subtitle,
    required this.icon,
    required this.steps,
    required this.actionLabel,
    required this.isBusy,
    required this.onPressed,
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
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: theme.colorScheme.primary.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(14),
                  ),
                  child: Icon(icon, color: theme.colorScheme.primary),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    title,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Text(
              subtitle,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 14),
            ...steps.map(
              (step) => Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Padding(
                      padding: EdgeInsets.only(top: 4),
                      child: Icon(Icons.arrow_right_alt, size: 18),
                    ),
                    const SizedBox(width: 6),
                    Expanded(child: Text(step)),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 12),
            ElevatedButton.icon(
              onPressed: isBusy ? null : onPressed,
              icon: const Icon(Icons.chevron_right),
              label: Text(actionLabel),
            ),
          ],
        ),
      ),
    );
  }
}
