import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/shared/presentation/product_visuals.dart';
import 'package:smart_vending_app/features/sessions/data/models/open_cabinet_session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/session_balance_banner.dart';

class SessionActiveScreen extends ConsumerStatefulWidget {
  final OpenCabinetSessionModel session;

  const SessionActiveScreen({super.key, required this.session});

  @override
  ConsumerState<SessionActiveScreen> createState() =>
      _SessionActiveScreenState();
}

class _SessionActiveScreenState extends ConsumerState<SessionActiveScreen> {
  late Timer _elapsedTimer;
  Timer? _cartPollTimer;
  late int _elapsedSeconds;
  bool _completionHandled = false;
  final _moneyFormat = NumberFormat.currency(
    locale: 'vi_VN',
    symbol: 'VND',
    decimalDigits: 0,
  );

  @override
  void initState() {
    super.initState();
    _elapsedSeconds = _calculateElapsedSeconds();
    _elapsedTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      setState(() => _elapsedSeconds = _calculateElapsedSeconds());
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      ref
          .read(sessionProvider)
          .watchTempCartForSession(widget.session.sessionId);
      _loadTempCart();
      ref.read(sessionProvider).loadBalanceForSession(widget.session.sessionId);
      ref
          .read(sessionProvider)
          .loadLifecycleForSession(widget.session.sessionId);
      _cartPollTimer = Timer.periodic(const Duration(seconds: 15), (_) {
        _loadTempCart(); // Bounded resync also covers an apparently healthy socket.
        ref
            .read(sessionProvider)
            .loadBalanceForSession(
              widget.session.sessionId,
              fallbackOnly: true,
            );
        ref
            .read(sessionProvider)
            .loadLifecycleForSession(
              widget.session.sessionId,
              fallbackOnly: true,
            );
      });
    });
  }

  void _navigateOnCompletion(SessionLifecycleModel? lifecycle) {
    if (_completionHandled ||
        lifecycle == null ||
        lifecycle.sessionId != widget.session.sessionId ||
        !lifecycle.isCompleted) {
      return;
    }
    _completionHandled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final userId = ref.read(authProvider).user?.id;
      if (userId != null) {
        unawaited(ref.read(walletProvider).loadWallet(userId, silent: true));
      }
      if (lifecycle.order != null) {
        ref.read(orderProvider).selectOrder(lifecycle.order!);
      }
      context.go(
        lifecycle.orderId == null
            ? '/sessions'
            : '/orders/${lifecycle.orderId}',
        extra: lifecycle.order,
      );
    });
  }

  @override
  void dispose() {
    _elapsedTimer.cancel();
    _cartPollTimer?.cancel();
    super.dispose();
  }

  int _calculateElapsedSeconds() {
    final elapsed = DateTime.now().difference(widget.session.openedAt);
    return elapsed.inSeconds < 0 ? 0 : elapsed.inSeconds;
  }

  Future<void> _loadTempCart({bool fallbackOnly = false}) async {
    await ref
        .read(sessionProvider)
        .loadTempCartForSession(
          widget.session.sessionId,
          fallbackOnly: fallbackOnly,
        );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final sessions = ref.watch(sessionProvider);
    final lifecycle = sessions.lifecycle?.sessionId == widget.session.sessionId
        ? sessions.lifecycle
        : null;
    _navigateOnCompletion(lifecycle);
    final cart = sessions.liveTempCart;
    final shortSessionId = widget.session.sessionId.length <= 8
        ? widget.session.sessionId
        : widget.session.sessionId.substring(0, 8);

    return Scaffold(
      appBar: AppBar(title: const Text('Active Session')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            _SessionHeader(
              elapsedSeconds: _elapsedSeconds,
              shortSessionId: shortSessionId,
            ),
            const SizedBox(height: 20),
            if (lifecycle != null && lifecycle.status != 'shopping') ...[
              _LifecyclePanel(lifecycle: lifecycle),
              const SizedBox(height: 16),
            ],
            _TempCartPanel(cart: cart, formatMoney: _formatMoney),
            SessionBalanceBanner(
              balance: sessions.balance?.sessionId == widget.session.sessionId
                  ? sessions.balance
                  : null,
              onTopUp: () => context.push('/topup'),
            ),
            if (sessions.error != null) ...[
              const SizedBox(height: 12),
              Text(
                sessions.error!,
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.error,
                ),
              ),
            ],
            const SizedBox(height: 24),
            SizedBox(
              height: 54,
              child: OutlinedButton.icon(
                onPressed: () => context.pop(),
                icon: const Icon(Icons.close),
                label: const Text('Close session'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  String _formatMoney(double value) => _moneyFormat.format(value);
}

class _LifecyclePanel extends StatelessWidget {
  final SessionLifecycleModel lifecycle;
  const _LifecyclePanel({required this.lifecycle});

  @override
  Widget build(BuildContext context) {
    final failed = lifecycle.status == 'payment_failed';
    final pending = lifecycle.status == 'pending_checkout';
    final message = switch (lifecycle.status) {
      'finalizing' => 'Checking cart...',
      'processing' => 'Đang tính tiền...',
      'awaiting_events' => 'Đang đồng bộ giỏ hàng...',
      'review_required' => 'Cần kiểm tra giỏ hàng. Chưa thanh toán.',
      'stuck_open' => 'Cửa mở quá lâu. Vui lòng đóng cửa.',
      'door_open_warning' => 'Vui lòng đóng cửa khi mua hàng xong.',
      'payment_processing' => 'Processing payment...',
      'payment_failed' => 'Payment failed',
      'pending_checkout' => 'Cart finalized — payment required',
      'completed' =>
        lifecycle.isCompleted
            ? 'Payment completed'
            : 'Payment confirmation pending',
      _ => lifecycle.status,
    };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(message, style: Theme.of(context).textTheme.titleMedium),
            if (lifecycle.failureReason != null) Text(lifecycle.failureReason!),
            if (lifecycle.isCompleted && lifecycle.walletBalance != null)
              Text(
                'Số dư ví: ${lifecycle.walletBalance!.toStringAsFixed(0)} VND',
              ),
            if ((failed || pending) && lifecycle.orderId != null) ...[
              TextButton(
                onPressed: () => context.push('/orders/${lifecycle.orderId}'),
                child: const Text('Review order / Retry payment'),
              ),
              TextButton(
                onPressed: () => context.push('/topup'),
                child: const Text('Top up wallet'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _SessionHeader extends StatelessWidget {
  final int elapsedSeconds;
  final String shortSessionId;

  const _SessionHeader({
    required this.elapsedSeconds,
    required this.shortSessionId,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: theme.colorScheme.primaryContainer,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        children: [
          Container(
            width: 56,
            height: 56,
            decoration: BoxDecoration(
              color: theme.colorScheme.primary,
              shape: BoxShape.circle,
            ),
            child: Icon(
              Icons.lock_open,
              color: theme.colorScheme.onPrimary,
              size: 30,
            ),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Cabinet is open',
                  style: theme.textTheme.titleLarge?.copyWith(
                    fontWeight: FontWeight.w800,
                    color: theme.colorScheme.onPrimaryContainer,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  'Session $shortSessionId',
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: theme.colorScheme.onPrimaryContainer.withValues(
                      alpha: 0.72,
                    ),
                  ),
                ),
              ],
            ),
          ),
          Text(
            '${elapsedSeconds}s',
            style: theme.textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.w800,
              color: theme.colorScheme.onPrimaryContainer,
            ),
          ),
        ],
      ),
    );
  }
}

class _TempCartPanel extends StatelessWidget {
  final LiveTempCartModel? cart;
  final String Function(double) formatMoney;

  const _TempCartPanel({required this.cart, required this.formatMoney});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final hasItems = cart != null && cart!.items.isNotEmpty;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  Icons.shopping_bag_outlined,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'Temporary Cart',
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
                _CartCountBadge(count: cart?.totalQuantity ?? 0),
              ],
            ),
            const SizedBox(height: 16),
            if (!hasItems)
              _EmptyCartState(theme: theme)
            else ...[
              ...cart!.items.map(
                (item) => Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: _TempCartItemTile(
                    item: item,
                    formatMoney: formatMoney,
                  ),
                ),
              ),
              const Divider(height: 20),
              Row(
                children: [
                  Text(
                    'Subtotal',
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const Spacer(),
                  Text(
                    formatMoney(cart!.subtotal),
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                      color: theme.colorScheme.primary,
                    ),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _TempCartItemTile extends StatelessWidget {
  final LiveTempCartItemModel item;
  final String Function(double) formatMoney;

  const _TempCartItemTile({required this.item, required this.formatMoney});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final totalWeight = item.unitWeightGrams * item.quantity;

    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        children: [
          _ProductThumbnail(sku: item.sku),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.name,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 6),
                Wrap(
                  spacing: 8,
                  runSpacing: 4,
                  children: [
                    _ItemMetaChip(
                      icon: Icons.scale_outlined,
                      label: '${totalWeight.toStringAsFixed(0)} g',
                    ),
                    _ItemMetaChip(
                      icon: Icons.close,
                      label: '${item.quantity} ${ProductVisuals.unitLabel}',
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                formatMoney(item.subtotal),
                style: theme.textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w800,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                formatMoney(item.unitPrice),
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ProductThumbnail extends StatelessWidget {
  final String sku;

  const _ProductThumbnail({required this.sku});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final productEmoji = ProductVisuals.productEmojiForSku(sku);

    return Container(
      width: 64,
      height: 64,
      decoration: BoxDecoration(
        color: ProductVisuals.backgroundForSku(
          sku,
          theme.colorScheme.secondaryContainer,
        ),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Center(
        child: productEmoji == null
            ? Icon(
                Icons.inventory_2_outlined,
                color: theme.colorScheme.onSecondaryContainer,
                size: 34,
              )
            : Text(productEmoji, style: const TextStyle(fontSize: 34)),
      ),
    );
  }
}

class _ItemMetaChip extends StatelessWidget {
  final IconData icon;
  final String label;

  const _ItemMetaChip({required this.icon, required this.label});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14, color: theme.colorScheme.onSurfaceVariant),
          const SizedBox(width: 4),
          Text(
            label,
            style: theme.textTheme.labelSmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
      ),
    );
  }
}

class _CartCountBadge extends StatelessWidget {
  final int count;

  const _CartCountBadge({required this.count});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      constraints: const BoxConstraints(minWidth: 34, minHeight: 28),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: theme.colorScheme.primaryContainer,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Text(
        count.toString(),
        textAlign: TextAlign.center,
        style: theme.textTheme.labelLarge?.copyWith(
          color: theme.colorScheme.onPrimaryContainer,
          fontWeight: FontWeight.w800,
        ),
      ),
    );
  }
}

class _EmptyCartState extends StatelessWidget {
  final ThemeData theme;

  const _EmptyCartState({required this.theme});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        children: [
          Icon(
            Icons.hourglass_empty_outlined,
            color: theme.colorScheme.onSurfaceVariant,
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              'Waiting for loadcell pickup detection.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
