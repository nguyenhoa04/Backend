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
    _currencyFormat = NumberFormat('#,##0', 'vi_VN');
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
    return '${_currencyFormat.format(value)} đ';
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final demo = ref.watch(demoProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('Quy trình thử nghiệm')),
      body: SafeArea(
        child: auth.user == null
            ? const AppEmptyView(
                icon: Icons.lock_outline,
                message: 'Đăng nhập để mở thử nghiệm Smart Grab-and-Go.',
              )
            : demo.isLoading && !demo.hasLoaded
            ? const AppLoading(message: 'Đang chuẩn bị dữ liệu thử nghiệm...')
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
                          'Chế độ thử nghiệm dùng giao diện giỏ hàng Flutter và gọi máy chủ thực tế. Ứng dụng mô phỏng các sự kiện thiết bị nên không cần Raspberry Pi.',
                    ),
                    const SizedBox(height: 12),
                    const AppInlineMessage(
                      tone: AppInlineMessageTone.info,
                      message:
                          'Trả lại sẽ xóa sản phẩm trước thanh toán. Hoàn tiền chỉ áp dụng cho đơn đã thanh toán.',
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
                      'Chọn kịch bản thử nghiệm',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Phiên thử nghiệm thủ công',
                      subtitle:
                          'Bắt đầu phiên mới và thêm sản phẩm thủ công từ danh mục thử nghiệm.',
                      icon: Icons.play_circle_outline,
                      steps: const [
                        'Bắt đầu phiên',
                        'Thêm sản phẩm thử nghiệm',
                        'Chốt giỏ hàng',
                        'Thanh toán đơn hàng',
                      ],
                      actionLabel: 'Bắt đầu thử nghiệm thủ công',
                      isBusy: demo.isLoading,
                      onPressed: _startManualFlow,
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Kịch bản 1: Mua hàng thông thường',
                      subtitle:
                          'Tải sẵn giỏ hàng để thử quy trình thanh toán thành công.',
                      icon: Icons.shopping_cart_checkout_outlined,
                      steps: demo.purchaseApiSteps,
                      actionLabel: 'Tải kịch bản mua hàng',
                      isBusy: demo.isLoading,
                      onPressed: _loadNormalScenario,
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Kịch bản 2: Trả lại sản phẩm',
                      subtitle:
                          'Tải sẵn sản phẩm rồi trả lại một món trước thanh toán để kiểm tra tổng tiền giỏ hàng đã giảm.',
                      icon: Icons.remove_shopping_cart_outlined,
                      steps: demo.purchaseApiSteps,
                      actionLabel: 'Tải kịch bản trả sản phẩm',
                      isBusy: demo.isLoading,
                      onPressed: _loadPutBackScenario,
                    ),
                    const SizedBox(height: 12),
                    _ScenarioCard(
                      title: 'Kịch bản 3: Hoàn tiền sau thanh toán',
                      subtitle:
                          'Mở lịch sử sau khi thanh toán thành công để hoàn tiền cho đơn đã trả.',
                      icon: Icons.assignment_return_outlined,
                      steps: demo.refundApiSteps,
                      actionLabel: 'Mở thử nghiệm hoàn tiền',
                      isBusy: false,
                      onPressed: () => context.push('/demo/history'),
                    ),
                    const SizedBox(height: 24),
                    OutlinedButton.icon(
                      onPressed: demo.checkoutResult == null
                          ? null
                          : () => context.push('/demo/result'),
                      icon: const Icon(Icons.receipt_long_outlined),
                      label: const Text('Xem kết quả thanh toán mới nhất'),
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
              'CHẾ ĐỘ THỬ NGHIỆM • KHÔNG CẦN RASPBERRY PI',
              style: TextStyle(
                color: Colors.white,
                fontWeight: FontWeight.w700,
                letterSpacing: 0.4,
              ),
            ),
          ),
          const SizedBox(height: 18),
          Text(
            'Thử nghiệm đề tài Smart Grab-and-Go',
            style: theme.textTheme.headlineSmall?.copyWith(
              color: Colors.white,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            'Dùng Flutter mô phỏng thay đổi giỏ hàng, đồng thời thực hiện quy trình phiên mua sắm, chốt giỏ, thanh toán và hoàn tiền qua máy chủ.',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: Colors.white.withValues(alpha: 0.9),
            ),
          ),
          const SizedBox(height: 18),
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              _SummaryChip(label: 'Ví', value: walletLabel),
              _SummaryChip(label: 'Đơn hàng', value: '$orderCount'),
              _SummaryChip(
                label: 'Gần nhất',
                value: latestOrderCode ?? 'Chưa có đơn hàng',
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
