import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/unlock_error_card.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/debt_summary_card.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/settlement_receipt.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/app/theme/app_theme.dart';
import 'package:smart_vending_app/features/orders/data/models/order_item_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/session_balance_banner.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/session_checkout_status.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/cart_count_badge.dart';
import 'package:smart_vending_app/shared/presentation/product_visuals.dart';

// ─────────────────────────────────────────────────────────────────────────────
// HomeScreen — top-level shell
// ─────────────────────────────────────────────────────────────────────────────

/// Redesigned home / session hub for the Smart Grab-and-Go cabinet.
///
/// Renders one of three completely different bodies depending on the current
/// session state:
///   • [_IdleBody]     — no active session; greet user, show balance, scan CTA.
///   • [_ActiveBody]   — live session in progress.
///   • [_CompletedBody]— most-recent session just finished; show receipt.
///
/// **Zero backend logic changes** — all data comes from [sessionProvider],
/// [walletProvider] and [authProvider] exactly as before.
class HomeScreen extends ConsumerStatefulWidget {
  const HomeScreen({super.key});

  @override
  ConsumerState<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends ConsumerState<HomeScreen> {
  int _navIndex = 0;
  late final SessionProvider _sessions;

  @override
  void initState() {
    super.initState();
    _sessions = ref.read(sessionProvider);
    WidgetsBinding.instance.addPostFrameCallback((_) => _bootstrap());
  }

  Future<void> _bootstrap() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) return;

    ref.read(debtProvider).refresh();

    // Load wallet balance silently so the home screen shows it immediately.
    await ref.read(walletProvider).loadWallet(userId, silent: true);

    if (!mounted) return;

    // Load + start polling sessions (same as before in session_status_screen).
    final sessions = ref.read(sessionProvider);
    await sessions.loadSessions(userId: userId);
    if (!mounted) return;
    sessions.startPolling(userId: userId);
  }

  @override
  void dispose() {
    _sessions.stopPolling();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(authProvider).user;
    final sessions = ref.watch(sessionProvider);

    // Determine which "body" to show based on latest session.
    final active = sessions.activeSession;
    final latest = sessions.sessions.isNotEmpty
        ? sessions.sessions.first
        : null;
    final displayed = active ?? latest;
    final lifecycle = sessions.lifecycle?.sessionId == displayed?.id
        ? sessions.lifecycle
        : null;
    final justCompleted =
        displayed != null &&
        lifecycle?.isCompleted == true &&
        DateTime.now()
                .difference(displayed.completedAt ?? lifecycle!.updatedAt)
                .inMinutes <
            5;

    Widget body;
    if (justCompleted) {
      body = _CompletedBody(session: displayed, lifecycle: lifecycle!);
    } else if (active != null ||
        const {
          'finalizing',
          'processing',
          'awaiting_events',
          'review_required',
          'payment_processing',
          'payment_failed',
          'pending_checkout',
        }.contains(lifecycle?.status) ||
        (latest?.status == 'completed' && _wasRecentlyCompleted(latest!))) {
      body = _ActiveBody(session: displayed!);
    } else {
      body = const _IdleBody();
    }

    return Scaffold(
      backgroundColor: AppTheme.surface,
      body: SafeArea(child: body),
      bottomNavigationBar: _BottomNav(
        currentIndex: _navIndex,
        onTap: (i) {
          setState(() => _navIndex = i);
          switch (i) {
            case 0:
              break; // already home
            case 1:
              context.push('/sessions');
            case 2:
              context.push('/wallet');
            case 3:
              context.push('/orders');
            case 4:
              if (user?.isAdmin == true) {
                context.push('/admin/cabinets');
              } else {
                context.push('/profile');
              }
          }
          // Reset to home tab after navigation so back returns cleanly.
          Future.microtask(() => setState(() => _navIndex = 0));
        },
        isAdmin: user?.isAdmin == true,
      ),
    );
  }

  /// Heuristic: "recently completed" = within the last 5 minutes.
  bool _wasRecentlyCompleted(SessionModel s) {
    final completed = s.completedAt ?? s.updatedAt;
    return DateTime.now().difference(completed).inMinutes < 5;
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Bottom navigation bar
// ─────────────────────────────────────────────────────────────────────────────

class _BottomNav extends StatelessWidget {
  final int currentIndex;
  final void Function(int) onTap;
  final bool isAdmin;

  const _BottomNav({
    required this.currentIndex,
    required this.onTap,
    required this.isAdmin,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: const BoxDecoration(
        color: Colors.white,
        border: Border(top: BorderSide(color: Color(0xFFEEF0F4), width: 1)),
      ),
      child: NavigationBar(
        selectedIndex: currentIndex,
        onDestinationSelected: onTap,
        backgroundColor: Colors.white,
        elevation: 0,
        height: 64,
        labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
        destinations: [
          const NavigationDestination(
            icon: Icon(Icons.home_outlined),
            selectedIcon: Icon(Icons.home_rounded),
            label: 'Trang chủ',
          ),
          const NavigationDestination(
            icon: Icon(Icons.shopping_bag_outlined),
            selectedIcon: Icon(Icons.shopping_bag_rounded),
            label: 'Phiên mua sắm',
          ),
          const NavigationDestination(
            icon: Icon(Icons.account_balance_wallet_outlined),
            selectedIcon: Icon(Icons.account_balance_wallet_rounded),
            label: 'Ví',
          ),
          const NavigationDestination(
            icon: Icon(Icons.receipt_long_outlined),
            selectedIcon: Icon(Icons.receipt_long_rounded),
            label: 'Đơn hàng',
          ),
          NavigationDestination(
            icon: const Icon(Icons.person_outline),
            selectedIcon: const Icon(Icons.person_rounded),
            label: 'Tài khoản',
          ),
        ],
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// State 1 — IDLE (no active session)
// ─────────────────────────────────────────────────────────────────────────────

class _IdleBody extends ConsumerWidget {
  const _IdleBody();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(authProvider).user;
    final wallet = ref.watch(walletProvider).wallet;
    final sessions = ref.watch(sessionProvider);
    final recentSessions = sessions.sessions.take(3).toList();

    final firstName = user?.fullName.split(' ').first ?? 'bạn';

    return RefreshIndicator(
      color: AppTheme.primary,
      onRefresh: () async {
        final uid = user?.id;
        if (uid == null) return;
        await ref.read(walletProvider).loadWallet(uid, silent: true);
        await ref.read(debtProvider).refresh();
        await ref.read(sessionProvider).refresh(userId: uid);
      },
      child: CustomScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        slivers: [
          // ── Header ──────────────────────────────────────────
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(24, 20, 24, 0),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          _greeting(),
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(color: AppTheme.textSecondary),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          firstName,
                          style: Theme.of(context).textTheme.headlineLarge
                              ?.copyWith(fontWeight: FontWeight.w800),
                        ),
                      ],
                    ),
                  ),
                  // Avatar/profile shortcut
                  GestureDetector(
                    onTap: () => context.push('/profile'),
                    child: CircleAvatar(
                      radius: 22,
                      backgroundColor: AppTheme.primaryLight,
                      child: Text(
                        firstName.isNotEmpty ? firstName[0].toUpperCase() : '?',
                        style: const TextStyle(
                          color: AppTheme.primary,
                          fontWeight: FontWeight.w700,
                          fontSize: 18,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SliverToBoxAdapter(child: SizedBox(height: 24)),

          // ── Wallet balance card ──────────────────────────────
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 24),
              child: _WalletCard(balance: wallet?.balance),
            ),
          ),
          const SliverToBoxAdapter(child: SizedBox(height: 20)),

          const SliverToBoxAdapter(
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: 24),
              child: DebtSummaryCard(),
            ),
          ),
          const SliverToBoxAdapter(
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: 24),
              child: UnlockErrorCard(),
            ),
          ),
          // ── Primary CTA: Scan to open cabinet ───────────────
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 24),
              child: _ScanCtaCard(),
            ),
          ),
          const SliverToBoxAdapter(child: SizedBox(height: 28)),

          // ── Quick actions row ────────────────────────────────
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 24),
              child: _QuickActions(),
            ),
          ),
          const SliverToBoxAdapter(child: SizedBox(height: 28)),

          // ── Recent sessions ──────────────────────────────────
          if (recentSessions.isNotEmpty) ...[
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 24),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Expanded(
                      child: Text(
                        'Hoạt động gần đây',
                        style: Theme.of(context).textTheme.titleLarge,
                      ),
                    ),
                    TextButton(
                      onPressed: () => context.push('/sessions'),
                      child: const Text('Xem tất cả'),
                    ),
                  ],
                ),
              ),
            ),
            const SliverToBoxAdapter(child: SizedBox(height: 8)),
            SliverList(
              delegate: SliverChildBuilderDelegate(
                (ctx, i) => Padding(
                  padding: const EdgeInsets.fromLTRB(24, 0, 24, 10),
                  child: _RecentSessionTile(session: recentSessions[i]),
                ),
                childCount: recentSessions.length,
              ),
            ),
          ] else
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 24),
                child: _EmptyActivityCard(),
              ),
            ),

          const SliverToBoxAdapter(child: SizedBox(height: 24)),
        ],
      ),
    );
  }

  String _greeting() {
    final hour = DateTime.now().hour;
    if (hour < 12) return 'Chào buổi sáng,';
    if (hour < 17) return 'Chào buổi chiều,';
    return 'Chào buổi tối,';
  }
}

// ─── Wallet balance card ──────────────────────────────────────────────────────

class _WalletCard extends StatelessWidget {
  final double? balance;
  const _WalletCard({this.balance});

  @override
  Widget build(BuildContext context) {
    final fmt = NumberFormat('#,##0', 'vi_VN');
    final hasBalance = balance != null;

    return Container(
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [AppTheme.primary, AppTheme.primaryDark],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(20),
        boxShadow: [
          BoxShadow(
            color: AppTheme.primary.withValues(alpha: 0.35),
            blurRadius: 20,
            offset: const Offset(0, 8),
          ),
        ],
      ),
      padding: const EdgeInsets.all(24),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Số dư ví',
                  style: TextStyle(
                    color: Colors.white70,
                    fontSize: 13,
                    fontWeight: FontWeight.w500,
                  ),
                ),
                const SizedBox(height: 8),
                hasBalance
                    ? Text(
                        '${fmt.format(balance)} đ',
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 28,
                          fontWeight: FontWeight.w800,
                          letterSpacing: -0.5,
                        ),
                      )
                    : Container(
                        height: 32,
                        width: 120,
                        decoration: BoxDecoration(
                          color: Colors.white24,
                          borderRadius: BorderRadius.circular(8),
                        ),
                      ),
                const SizedBox(height: 6),
                const Text(
                  'Xem điều kiện mua hàng bên dưới',
                  style: TextStyle(color: Colors.white60, fontSize: 12),
                ),
              ],
            ),
          ),
          Container(
            width: 44,
            height: 44,
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.2),
              borderRadius: BorderRadius.circular(12),
            ),
            child: IconButton(
              icon: const Icon(
                Icons.add_rounded,
                color: Colors.white,
                size: 22,
              ),
              tooltip: 'Nạp tiền vào ví',
              onPressed: () => context.push('/topup'),
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Scan CTA card ────────────────────────────────────────────────────────────

class _ScanCtaCard extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: () => context.push('/qr-scan'),
      child: Container(
        decoration: BoxDecoration(
          color: AppTheme.surfaceCard,
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: const Color(0xFFEEF0F4), width: 1.5),
        ),
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 18),
        child: Row(
          children: [
            Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(
                color: AppTheme.primaryLight,
                borderRadius: BorderRadius.circular(14),
              ),
              child: const Icon(
                Icons.qr_code_scanner_rounded,
                color: AppTheme.primary,
                size: 28,
              ),
            ),
            const SizedBox(width: 16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Quét mã QR để mở tủ',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    'Chạm để quét mã và bắt đầu mua sắm',
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: AppTheme.textSecondary,
                    ),
                  ),
                ],
              ),
            ),
            const Icon(
              Icons.arrow_forward_ios_rounded,
              size: 15,
              color: AppTheme.textSecondary,
            ),
          ],
        ),
      ),
    );
  }
}

// ─── Quick actions ────────────────────────────────────────────────────────────

class _QuickActions extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    final actions = [
      _QuickAction(
        icon: Icons.receipt_long_outlined,
        label: 'Đơn hàng',
        route: '/orders',
        color: const Color(0xFF3B82F6),
        bg: const Color(0xFFEFF6FF),
      ),
      _QuickAction(
        icon: Icons.account_balance_wallet_outlined,
        label: 'Nạp tiền',
        route: '/topup',
        color: const Color(0xFFFF7043),
        bg: const Color(0xFFFFF3F0),
      ),
      _QuickAction(
        icon: Icons.history_outlined,
        label: 'Lịch sử',
        route: '/sessions',
        color: const Color(0xFF10B981),
        bg: const Color(0xFFECFDF5),
      ),
    ];

    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: actions
          .map((a) => Expanded(child: _QuickActionButton(action: a)))
          .toList(),
    );
  }
}

class _QuickAction {
  final IconData icon;
  final String label;
  final String route;
  final Color color;
  final Color bg;
  const _QuickAction({
    required this.icon,
    required this.label,
    required this.route,
    required this.color,
    required this.bg,
  });
}

class _QuickActionButton extends StatelessWidget {
  final _QuickAction action;
  const _QuickActionButton({required this.action});

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: () => context.push(action.route),
      child: Column(
        children: [
          Container(
            width: 56,
            height: 56,
            decoration: BoxDecoration(
              color: action.bg,
              borderRadius: BorderRadius.circular(16),
            ),
            child: Icon(action.icon, color: action.color, size: 24),
          ),
          const SizedBox(height: 8),
          Text(
            action.label,
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w500,
              color: AppTheme.textSecondary,
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Recent session tile ──────────────────────────────────────────────────────

class _RecentSessionTile extends StatelessWidget {
  final SessionModel session;
  const _RecentSessionTile({required this.session});

  @override
  Widget build(BuildContext context) {
    final fmt = NumberFormat('#,##0', 'vi_VN');
    final timeFmt = AppVi.dateFormat('dd MMM · HH:mm');
    final color = AppTheme.sessionStatusColor(session.status);
    final icon = AppTheme.sessionStatusIcon(session.status);
    final label = AppTheme.sessionStatusLabel(session.status);

    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surfaceCard,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: () => context.push('/sessions'),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
          child: Row(
            children: [
              Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(icon, color: color, size: 20),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      session.cabinetCode != null
                          ? 'Tủ ${session.cabinetCode}'
                          : 'Phiên mua sắm tại tủ',
                      style: Theme.of(context).textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      timeFmt.format(session.createdAt.toLocal()),
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                  ],
                ),
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(
                    '${fmt.format(session.totalAmount)} đ',
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 4),
                  _StatusPill(label: label, color: color),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _EmptyActivityCard extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surfaceCard,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
      ),
      padding: const EdgeInsets.symmetric(vertical: 32, horizontal: 24),
      child: Column(
        children: [
          Container(
            width: 60,
            height: 60,
            decoration: BoxDecoration(
              color: AppTheme.primaryLight,
              borderRadius: BorderRadius.circular(18),
            ),
            child: const Icon(
              Icons.shopping_bag_outlined,
              color: AppTheme.primary,
              size: 30,
            ),
          ),
          const SizedBox(height: 16),
          Text(
            'Chưa có hoạt động',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: 6),
          Text(
            'Quét mã QR trên tủ để bắt đầu lần mua sắm đầu tiên',
            textAlign: TextAlign.center,
            style: Theme.of(
              context,
            ).textTheme.bodyMedium?.copyWith(color: AppTheme.textSecondary),
          ),
        ],
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// State 2 — ACTIVE SESSION
// ─────────────────────────────────────────────────────────────────────────────

class _ActiveBody extends ConsumerStatefulWidget {
  final SessionModel session;
  const _ActiveBody({required this.session});

  @override
  ConsumerState<_ActiveBody> createState() => _ActiveBodyState();
}

class _ActiveBodyState extends ConsumerState<_ActiveBody> {
  String? _lastFetchedSessionId;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _tryFetchOrder());
  }

  @override
  void didUpdateWidget(_ActiveBody oldWidget) {
    super.didUpdateWidget(oldWidget);
    // Re-fetch if the session ID changed or status progressed to checkout.
    if (oldWidget.session.id != widget.session.id ||
        oldWidget.session.status != widget.session.status) {
      _tryFetchOrder();
    }
  }

  Future<void> _tryFetchOrder() async {
    final sid = widget.session.id;
    final key = '${sid}_${widget.session.status}';
    if (_lastFetchedSessionId == key) return; // debounce per sessionId+status
    _lastFetchedSessionId = key;
    // Fire-and-forget: silently load the order for this session.
    // The orderProvider caches it; widgets rebuild automatically.
    await ref.read(orderProvider).loadOrderBySession(sid);
  }

  @override
  Widget build(BuildContext context) {
    final sessions = ref.watch(sessionProvider);
    final lifecycle = sessions.lifecycle?.sessionId == widget.session.id
        ? sessions.lifecycle
        : null;
    final balance = sessions.balance?.sessionId == widget.session.id
        ? sessions.balance
        : null;
    final order =
        lifecycle?.order ??
        ref.watch(orderProvider).orderForSession(widget.session.id);
    final liveTempCart = sessions.liveTempCart?.sessionId == widget.session.id
        ? sessions.liveTempCart
        : null;
    final fmt = NumberFormat('#,##0', 'vi_VN');
    final color = AppTheme.sessionStatusColor(widget.session.status);
    final liveCartItems = _orderItemsFromLiveTempCart(liveTempCart);
    final cartItems = liveCartItems ?? order?.items ?? <OrderItemModel>[];
    final displayTotal =
        liveTempCart?.subtotal ??
        order?.finalAmount ??
        widget.session.totalAmount;

    return CustomScrollView(
      slivers: [
        // ── Hero status banner ───────────────────────────────
        SliverToBoxAdapter(
          child: lifecycle != null && lifecycle.status != 'shopping'
              ? Padding(
                  padding: const EdgeInsets.fromLTRB(24, 20, 24, 0),
                  child: SessionCheckoutStatus(lifecycle: lifecycle),
                )
              : _SessionHeroBanner(session: widget.session, statusColor: color),
        ),
        const SliverToBoxAdapter(child: SizedBox(height: 16)),

        const SliverToBoxAdapter(
          child: Padding(
            padding: EdgeInsets.symmetric(horizontal: 24),
            child: DebtSummaryCard(),
          ),
        ),
        // ── Session info card ────────────────────────────────
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: _SessionInfoCard(
              session: widget.session,
              fmtMoney: fmt,
              displayTotal: displayTotal,
            ),
          ),
        ),
        const SliverToBoxAdapter(child: SizedBox(height: 16)),

        // ── Backend-authoritative wallet warning ────────────
        if (balance?.insufficientBalance == true) ...[
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 24),
              child: SessionBalanceBanner(
                balance: balance,
                onTopUp: () => context.push('/topup'),
              ),
            ),
          ),
          const SliverToBoxAdapter(child: SizedBox(height: 20)),
        ],

        // ── Cart items ───────────────────────────────────────
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: _CartSection(
              session: widget.session,
              items: cartItems,
              fmt: fmt,
            ),
          ),
        ),
        const SliverToBoxAdapter(child: SizedBox(height: 20)),

        // ── Live status description ──────────────────────────
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: _LiveStatusCard(
              session: widget.session,
              lifecycle: lifecycle,
            ),
          ),
        ),
        const SliverToBoxAdapter(child: SizedBox(height: 20)),

        // ── Progress timeline ────────────────────────────────
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: _ActiveTimeline(
              session: widget.session,
              lifecycle: lifecycle,
            ),
          ),
        ),
        const SliverToBoxAdapter(child: SizedBox(height: 24)),

        // ── View full session detail CTA ─────────────────────
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: OutlinedButton.icon(
              onPressed: () => context.push('/sessions'),
              icon: const Icon(Icons.open_in_new_rounded, size: 18),
              label: const Text('Xem chi tiết phiên mua sắm'),
            ),
          ),
        ),
        const SliverToBoxAdapter(child: SizedBox(height: 24)),
      ],
    );
  }

  List<OrderItemModel>? _orderItemsFromLiveTempCart(LiveTempCartModel? cart) {
    if (cart == null) {
      return null;
    }
    if (cart.items.isEmpty) {
      return <OrderItemModel>[];
    }
    final now = DateTime.now();
    return cart.items
        .map(
          (item) => OrderItemModel(
            id: 'temp-${item.sku}',
            productId: item.productId,
            skuSnapshot: item.sku,
            productNameSnapshot: item.name,
            unitPrice: item.unitPrice,
            quantity: item.quantity,
            lineTotal: item.subtotal,
            createdAt: now,
            updatedAt: cart.updatedAt,
          ),
        )
        .toList();
  }
}

// ─── Hero banner ──────────────────────────────────────────────────────────────

class _SessionHeroBanner extends StatelessWidget {
  final SessionModel session;
  final Color statusColor;

  const _SessionHeroBanner({required this.session, required this.statusColor});

  String _bannerMessage() {
    switch (session.status) {
      case 'authorized':
        return 'Đang mở khóa tủ…';
      case 'unlocked':
        return 'Tủ đã sẵn sàng — hãy mở cửa!';
      case 'shopping':
        return 'Bạn có thể lấy hoặc trả sản phẩm';
      case 'completed':
        return 'Đang chờ xác nhận thanh toán';
      case 'pending_checkout':
        return 'Đang xử lý đơn hàng...';
      default:
        return 'Phiên mua sắm đang diễn ra';
    }
  }

  String _bannerSubtitle() {
    switch (session.status) {
      case 'authorized':
        return 'Mã QR đã được chấp nhận. Khóa sẽ mở trong giây lát.';
      case 'unlocked':
        return 'Tủ đã được mở khóa. Hãy mở cửa để chọn sản phẩm.';
      case 'shopping':
        return 'Sản phẩm đang được ghi nhận tự động. Hãy đóng cửa khi mua sắm xong.';
      case 'completed':
      case 'pending_checkout':
        return 'Đang chờ xác nhận đơn hàng. Thông tin sẽ tự động cập nhật.';
      default:
        return 'Máy chủ đang xử lý phiên mua sắm.';
    }
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.fromLTRB(24, 20, 24, 0),
      decoration: BoxDecoration(
        color: statusColor.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(
          color: statusColor.withValues(alpha: 0.3),
          width: 1.5,
        ),
      ),
      padding: const EdgeInsets.all(20),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Animated pulse dot
          _PulseDot(color: statusColor),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  session.status == 'completed'
                      ? 'Đang xác nhận thanh toán'
                      : AppTheme.sessionStatusLabel(session.status),
                  style: TextStyle(
                    color: statusColor,
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.8,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  _bannerMessage(),
                  style: Theme.of(context).textTheme.titleLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: AppTheme.textPrimary,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  _bannerSubtitle(),
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: AppTheme.textSecondary,
                    height: 1.5,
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

// ─── Animated pulse dot ───────────────────────────────────────────────────────

class _PulseDot extends StatefulWidget {
  final Color color;
  const _PulseDot({required this.color});

  @override
  State<_PulseDot> createState() => _PulseDotState();
}

class _PulseDotState extends State<_PulseDot>
    with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;
  late final Animation<double> _scale;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 900),
    )..repeat(reverse: true);
    _scale = Tween<double>(
      begin: 0.8,
      end: 1.2,
    ).animate(CurvedAnimation(parent: _ctrl, curve: Curves.easeInOut));
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 28,
      height: 28,
      child: Stack(
        alignment: Alignment.center,
        children: [
          ScaleTransition(
            scale: _scale,
            child: Container(
              width: 22,
              height: 22,
              decoration: BoxDecoration(
                color: widget.color.withValues(alpha: 0.25),
                shape: BoxShape.circle,
              ),
            ),
          ),
          Container(
            width: 10,
            height: 10,
            decoration: BoxDecoration(
              color: widget.color,
              shape: BoxShape.circle,
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Session info card ────────────────────────────────────────────────────────

class _SessionInfoCard extends StatelessWidget {
  final SessionModel session;
  final NumberFormat fmtMoney;
  final double? displayTotal;

  const _SessionInfoCard({
    required this.session,
    required this.fmtMoney,
    this.displayTotal,
  });

  @override
  Widget build(BuildContext context) {
    final timeFmt = AppVi.dateFormat('HH:mm');

    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surfaceCard,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
      ),
      padding: const EdgeInsets.all(20),
      child: Column(
        children: [
          Row(
            children: [
              _InfoChip(
                label: 'Tủ bán hàng',
                value: session.cabinetCode ?? '—',
                icon: Icons.inventory_2_outlined,
              ),
              const SizedBox(width: 12),
              _InfoChip(
                label: 'Thời điểm mở',
                value: session.openedAt != null
                    ? timeFmt.format(session.openedAt!.toLocal())
                    : '—',
                icon: Icons.access_time_rounded,
              ),
            ],
          ),
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: AppTheme.surface,
              borderRadius: BorderRadius.circular(14),
            ),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: Text(
                    'Tổng tiền hiện tại',
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: AppTheme.textSecondary,
                    ),
                  ),
                ),
                Flexible(
                  child: Text(
                    '${fmtMoney.format(displayTotal ?? session.totalAmount)} đ',
                    textAlign: TextAlign.end,
                    style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                      color: AppTheme.primary,
                      fontWeight: FontWeight.w800,
                    ),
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

class _InfoChip extends StatelessWidget {
  final String label;
  final String value;
  final IconData icon;

  const _InfoChip({
    required this.label,
    required this.value,
    required this.icon,
  });

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Row(
          children: [
            Icon(icon, size: 16, color: AppTheme.textSecondary),
            const SizedBox(width: 8),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: AppTheme.textSecondary,
                    ),
                  ),
                  Text(
                    value,
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

// ─── Live status description card ─────────────────────────────────────────────

class _LiveStatusCard extends StatelessWidget {
  final SessionModel session;
  final SessionLifecycleModel? lifecycle;
  const _LiveStatusCard({required this.session, this.lifecycle});

  String _tip() {
    switch (lifecycle?.status) {
      case 'review_required':
        return 'Giao dịch cần được xác minh. Vui lòng xem chi tiết phiên để theo dõi.';
      case 'payment_failed':
        return 'Thanh toán thất bại. Hãy nạp tiền nếu cần rồi kiểm tra đơn hàng để thử lại.';
      case 'completed':
        return 'Đang chờ xác nhận thanh toán.';
      case 'finalizing':
      case 'processing':
      case 'awaiting_events':
      case 'payment_processing':
      case 'pending_checkout':
        return 'Thông tin thanh toán sẽ tự động cập nhật.';
    }
    switch (session.status) {
      case 'shopping':
        return '💡 Bạn có thể lấy thêm sản phẩm hoặc trả lại để xóa khỏi giỏ hàng.';
      case 'unlocked':
        return '🚪 Hãy mở cửa và chọn sản phẩm.';
      case 'pending_checkout':
        return '⏳ Vui lòng chờ gần tủ — thanh toán sẽ được xử lý tự động.';
      default:
        return '📡 Thông tin đang được cập nhật sau mỗi vài giây.';
    }
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surfaceCard,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
      ),
      padding: const EdgeInsets.all(16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(
            Icons.info_outline_rounded,
            color: AppTheme.textSecondary,
            size: 18,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              _tip(),
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: AppTheme.textSecondary,
                height: 1.5,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Active session timeline ──────────────────────────────────────────────────

class _ActiveTimeline extends StatelessWidget {
  final SessionModel session;
  final SessionLifecycleModel? lifecycle;
  const _ActiveTimeline({required this.session, this.lifecycle});

  String get _progressStatus => lifecycle?.isCompleted == true
      ? 'completed'
      : lifecycle != null &&
            [
              'finalizing',
              'processing',
              'awaiting_events',
              'review_required',
              'payment_processing',
              'payment_failed',
              'pending_checkout',
              'completed',
            ].contains(lifecycle!.status)
      ? 'pending_checkout'
      : session.status == 'completed'
      ? 'pending_checkout'
      : session.status;

  static const _steps = [
    ('authorized', 'Đã xác thực'),
    ('unlocked', 'Đã mở tủ'),
    ('shopping', 'Đang mua sắm'),
    ('pending_checkout', 'Đang chốt giỏ hàng'),
    ('completed', 'Hoàn tất'),
  ];

  bool _isReached(String stepStatus) {
    const order = [
      'created',
      'authorized',
      'unlocked',
      'shopping',
      'pending_checkout',
      'completed',
    ];
    final cur = order.indexOf(_progressStatus);
    final step = order.indexOf(stepStatus);
    if (cur == -1 || step == -1) return false;
    return cur >= step;
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surfaceCard,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
      ),
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Tiến trình phiên mua sắm',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: 16),
          ..._steps.asMap().entries.map((e) {
            final idx = e.key;
            final (status, label) = e.value;
            final reached = _isReached(status);
            final isLast = idx == _steps.length - 1;
            final isCurrent = _progressStatus == status;
            final color = reached ? AppTheme.primary : AppTheme.textHint;

            return IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SizedBox(
                    width: 28,
                    child: Column(
                      children: [
                        Container(
                          width: 14,
                          height: 14,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: reached ? color : Colors.transparent,
                            border: Border.all(color: color, width: 1.8),
                          ),
                          child: reached
                              ? const Icon(
                                  Icons.check,
                                  size: 8,
                                  color: Colors.white,
                                )
                              : null,
                        ),
                        if (!isLast)
                          Expanded(
                            child: Container(
                              width: 2,
                              color: reached
                                  ? AppTheme.primary.withValues(alpha: 0.3)
                                  : const Color(0xFFEEF0F4),
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Padding(
                      padding: EdgeInsets.only(bottom: isLast ? 0 : 16.0),
                      child: Text(
                        label,
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          color: reached
                              ? AppTheme.textPrimary
                              : AppTheme.textHint,
                          fontWeight: isCurrent
                              ? FontWeight.w700
                              : FontWeight.normal,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            );
          }),
        ],
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// State 3 — SESSION COMPLETED
// ─────────────────────────────────────────────────────────────────────────────

class _CompletedBody extends ConsumerWidget {
  final SessionModel session;
  final SessionLifecycleModel lifecycle;
  const _CompletedBody({required this.session, required this.lifecycle});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final wallet = ref.watch(walletProvider).wallet;
    final fmt = NumberFormat('#,##0', 'vi_VN');
    final timeFmt = AppVi.dateFormat('dd MMM yyyy • HH:mm');

    return SingleChildScrollView(
      padding: const EdgeInsets.all(24),
      child: Column(
        children: [
          const SizedBox(height: 20),

          // ── Success icon ─────────────────────────────────────
          Container(
            width: 80,
            height: 80,
            decoration: BoxDecoration(
              gradient: const LinearGradient(
                colors: [AppTheme.primary, AppTheme.primaryDark],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              ),
              borderRadius: BorderRadius.circular(24),
              boxShadow: [
                BoxShadow(
                  color: AppTheme.primary.withValues(alpha: 0.4),
                  blurRadius: 20,
                  offset: const Offset(0, 8),
                ),
              ],
            ),
            child: const Icon(
              Icons.check_rounded,
              color: Colors.white,
              size: 44,
            ),
          ),
          const SizedBox(height: 20),

          Text(
            lifecycle.paymentStatus == 'paid'
                ? 'Thanh toán thành công'
                : lifecycle.isDebtBacked
                ? 'Đã hoàn tất mua hàng • Còn công nợ'
                : 'Phiên mua sắm đã hoàn tất',
            style: Theme.of(
              context,
            ).textTheme.headlineLarge?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 8),
          Text(
            lifecycle.paymentStatus == 'paid'
                ? 'Thanh toán đã được xác nhận'
                : lifecycle.isDebtBacked
                ? 'Nạp tiền để thanh toán số nợ còn lại.'
                : 'Không cần thanh toán',
            style: Theme.of(
              context,
            ).textTheme.bodyMedium?.copyWith(color: AppTheme.textSecondary),
          ),
          const SizedBox(height: 28),

          SettlementReceipt(lifecycle: lifecycle),
          const DebtSummaryCard(),
          // ── Receipt card ─────────────────────────────────────
          Container(
            decoration: BoxDecoration(
              color: AppTheme.surfaceCard,
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
            ),
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.all(20),
                  child: Column(
                    children: [
                      _ReceiptRow(
                        label: 'Tủ bán hàng',
                        value: session.cabinetCode ?? '—',
                      ),
                      const _Divider(),
                      _ReceiptRow(
                        label: 'Mã phiên mua sắm',
                        value: session.sessionCode,
                        valueStyle: const TextStyle(
                          fontSize: 12,
                          fontFamily: 'monospace',
                          color: AppTheme.textSecondary,
                        ),
                      ),
                      const _Divider(),
                      _ReceiptRow(
                        label: 'Thời điểm hoàn tất',
                        value: timeFmt.format(
                          (session.completedAt ?? lifecycle.updatedAt)
                              .toLocal(),
                        ),
                      ),
                    ],
                  ),
                ),
                Container(
                  decoration: const BoxDecoration(
                    color: AppTheme.surface,
                    borderRadius: BorderRadius.vertical(
                      bottom: Radius.circular(20),
                    ),
                  ),
                  padding: const EdgeInsets.symmetric(
                    horizontal: 20,
                    vertical: 16,
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Expanded(
                        child: Text(
                          'Tổng đơn hàng',
                          style: Theme.of(context).textTheme.titleMedium
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                      ),
                      Flexible(
                        child: Text(
                          '${fmt.format(lifecycle.finalAmount)} đ',
                          textAlign: TextAlign.end,
                          style: Theme.of(context).textTheme.headlineMedium
                              ?.copyWith(
                                color: AppTheme.primary,
                                fontWeight: FontWeight.w800,
                              ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),

          // ── Remaining balance ────────────────────────────────
          if (lifecycle.walletBalance != null || wallet != null)
            Container(
              decoration: BoxDecoration(
                color: AppTheme.primaryLight,
                borderRadius: BorderRadius.circular(16),
              ),
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
              child: Row(
                children: [
                  const Icon(
                    Icons.account_balance_wallet_outlined,
                    color: AppTheme.primary,
                    size: 20,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      'Số dư còn lại',
                      style: const TextStyle(
                        color: AppTheme.primary,
                        fontWeight: FontWeight.w600,
                        fontSize: 14,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Flexible(
                    child: Text(
                      '${fmt.format(lifecycle.walletBalance ?? wallet!.balance)} đ',
                      textAlign: TextAlign.end,
                      style: const TextStyle(
                        color: AppTheme.primary,
                        fontWeight: FontWeight.w800,
                        fontSize: 16,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 28),

          // ── CTAs ─────────────────────────────────────────────
          ElevatedButton.icon(
            onPressed: () => context.push('/orders'),
            icon: const Icon(Icons.receipt_long_outlined, size: 18),
            label: const Text('Xem chi tiết đơn hàng'),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: () => context.push('/qr-scan'),
            icon: const Icon(Icons.qr_code_scanner_rounded, size: 18),
            label: const Text('Mở tủ khác'),
          ),
          const SizedBox(height: 24),
        ],
      ),
    );
  }
}

class _ReceiptRow extends StatelessWidget {
  final String label;
  final String value;
  final TextStyle? valueStyle;

  const _ReceiptRow({
    required this.label,
    required this.value,
    this.valueStyle,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Expanded(
            child: Text(
              label,
              style: Theme.of(
                context,
              ).textTheme.bodyMedium?.copyWith(color: AppTheme.textSecondary),
            ),
          ),
          Flexible(
            child: Text(
              value,
              textAlign: TextAlign.end,
              style:
                  valueStyle ??
                  Theme.of(
                    context,
                  ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }
}

class _Divider extends StatelessWidget {
  const _Divider();

  @override
  Widget build(BuildContext context) {
    return const Divider(height: 1, thickness: 1, color: Color(0xFFEEF0F4));
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Shared helpers
// ─────────────────────────────────────────────────────────────────────────────

class _StatusPill extends StatelessWidget {
  final String label;
  final Color color;

  const _StatusPill({required this.label, required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(6),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: color,
          fontSize: 11,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Cart section — shown inside the active session body
// ─────────────────────────────────────────────────────────────────────────────

/// Shows the confirmed cart items fetched from [GET /orders/by-session/{id}].
///
/// • When items are available (order created by backend after cart finalization)
///   it displays one [_CartItemCard] per product.
/// • When the session is still in [authorized / unlocked / shopping] and no
///   order exists yet, it shows a friendly tracking placeholder.
///   **No cart items are fabricated locally — always reads from the backend.**
class _CartSection extends StatelessWidget {
  final SessionModel session;
  final List<OrderItemModel> items;
  final NumberFormat fmt;

  const _CartSection({
    required this.session,
    required this.items,
    required this.fmt,
  });

  /// Whether the backend could have created an order yet.
  bool get _orderMayExist =>
      session.status == 'pending_checkout' || session.status == 'completed';

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // ── Section header ──────────────────────────────────
        Row(
          children: [
            const Icon(
              Icons.shopping_basket_outlined,
              size: 18,
              color: AppTheme.textSecondary,
            ),
            const SizedBox(width: 8),
            Text('Giỏ hàng', style: Theme.of(context).textTheme.titleLarge),
            const Spacer(),
            Flexible(
              child: CartCountBadge(
                productTypes: items
                    .where((item) => item.quantity > 0)
                    .map((item) => item.skuSnapshot)
                    .toSet()
                    .length,
                totalQuantity: items.fold<int>(
                  0,
                  (total, item) => total + item.quantity,
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),

        // ── Content ─────────────────────────────────────────
        if (items.isNotEmpty) ...[
          ...items.map(
            (item) => Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: _CartItemCard(item: item, fmt: fmt),
            ),
          ),
        ] else if (_orderMayExist)
          // Order should exist but items list is empty — show spinner briefly.
          const Center(
            child: Padding(
              padding: EdgeInsets.symmetric(vertical: 16),
              child: SizedBox(
                width: 20,
                height: 20,
                child: CircularProgressIndicator(
                  strokeWidth: 2,
                  color: AppTheme.primary,
                ),
              ),
            ),
          )
        else
          // Session is still in early state — items not tracked yet.
          _TrackingPlaceholder(session: session),
      ],
    );
  }
}

// ─── Cart item card ───────────────────────────────────────────────────────────

/// Displays one line item from a finalized backend order.
///
/// Layout:
///   [Product Avatar] [Name + SKU chip]          [Qty × price  Subtotal]
///                    [Pricing unit label]        [line_total]
class _CartItemCard extends StatelessWidget {
  final OrderItemModel item;
  final NumberFormat fmt;

  const _CartItemCard({required this.item, required this.fmt});

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surfaceCard,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
      ),
      padding: const EdgeInsets.all(14),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // ── Product thumbnail (avatar) ──────────────────
          _ProductAvatar(name: item.productNameSnapshot, sku: item.skuSnapshot),
          const SizedBox(width: 14),

          // ── Name + details ──────────────────────────────
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.productNameSnapshot,
                  style: Theme.of(
                    context,
                  ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 4),
                // SKU chip
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 7,
                    vertical: 2,
                  ),
                  decoration: BoxDecoration(
                    color: AppTheme.surfaceDim,
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(
                    item.skuSnapshot,
                    style: const TextStyle(
                      fontSize: 10,
                      fontWeight: FontWeight.w500,
                      color: AppTheme.textSecondary,
                      letterSpacing: 0.3,
                    ),
                  ),
                ),
                const SizedBox(height: 6),
                // Pricing unit row
                Row(
                  children: [
                    const Icon(
                      Icons.scale_outlined,
                      size: 13,
                      color: AppTheme.textSecondary,
                    ),
                    const SizedBox(width: 4),
                    Expanded(
                      child: Text(
                        '${fmt.format(item.unitPrice)} đ / ${ProductVisuals.unitLabel}',
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: AppTheme.textSecondary,
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(width: 12),

          // ── Qty + subtotal ──────────────────────────────
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              // Quantity badge
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 4,
                ),
                decoration: BoxDecoration(
                  color: AppTheme.primaryLight,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  '×${item.quantity}',
                  style: const TextStyle(
                    color: AppTheme.primary,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              const SizedBox(height: 8),
              // Line total
              Text(
                '${fmt.format(item.lineTotal)} đ',
                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: AppTheme.textPrimary,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

// ─── Product avatar ───────────────────────────────────────────────────────────

/// Deterministic colored thumbnail generated from the product name.
///
/// Since the backend has no image URL, this renders a rounded square with
/// the product initials on a consistent hue derived from the product name hash.
/// Visually it looks polished and product-unique without any remote images.
class _ProductAvatar extends StatelessWidget {
  final String name;
  final String sku;

  const _ProductAvatar({required this.name, required this.sku});

  /// Turn a string into a stable hue in [0, 360).
  static double _hueFor(String s) {
    var hash = 0;
    for (final c in s.codeUnits) {
      hash = c + ((hash << 5) - hash);
    }
    return (hash.abs() % 360).toDouble();
  }

  /// Extract up to 2 initials from the product name.
  static String _initials(String name) {
    final words = name.trim().split(RegExp(r'\s+'));
    if (words.isEmpty) return '?';
    if (words.length == 1) return words[0][0].toUpperCase();
    return '${words[0][0]}${words[1][0]}'.toUpperCase();
  }

  @override
  Widget build(BuildContext context) {
    final hue = _hueFor(name);
    final bgColor = HSLColor.fromAHSL(1.0, hue, 0.55, 0.92).toColor();
    final fgColor = HSLColor.fromAHSL(1.0, hue, 0.55, 0.30).toColor();
    final initials = _initials(name);
    final productEmoji = ProductVisuals.productEmojiForSku(sku);

    return Container(
      width: 60,
      height: 60,
      decoration: BoxDecoration(
        color: bgColor,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: fgColor.withValues(alpha: 0.2), width: 1),
      ),
      child: Center(
        child: productEmoji == null
            ? Text(
                initials,
                style: TextStyle(
                  color: fgColor,
                  fontSize: 20,
                  fontWeight: FontWeight.w800,
                  letterSpacing: -0.5,
                ),
              )
            : Text(productEmoji, style: const TextStyle(fontSize: 30)),
      ),
    );
  }
}

// ─── Tracking placeholder ─────────────────────────────────────────────────────

/// Shown while the session is in [authorized / unlocked / shopping] —
/// the backend hasn't created an order yet so there are no items to show.
class _TrackingPlaceholder extends StatelessWidget {
  final SessionModel session;
  const _TrackingPlaceholder({required this.session});

  String _message() {
    switch (session.status) {
      case 'authorized':
        return 'Tủ đang mở khóa — sản phẩm sẽ xuất hiện khi bạn bắt đầu mua sắm.';
      case 'unlocked':
        return 'Hãy mở cửa và lấy sản phẩm. Giỏ hàng sẽ tự động cập nhật.';
      case 'shopping':
        return 'Tủ đang ghi nhận sản phẩm. Giỏ hàng sẽ tự động cập nhật khi bạn lấy hoặc trả sản phẩm.';
      default:
        return 'Giỏ hàng sẽ xuất hiện tại đây khi phiên mua sắm bắt đầu.';
    }
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surfaceCard,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: const Color(0xFFEEF0F4), width: 1),
      ),
      padding: const EdgeInsets.all(20),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: AppTheme.primaryLight,
              borderRadius: BorderRadius.circular(12),
            ),
            child: const Icon(
              Icons.inventory_2_outlined,
              color: AppTheme.primary,
              size: 20,
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Giỏ hàng đang trống',
                  style: Theme.of(
                    context,
                  ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 4),
                Text(
                  _message(),
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: AppTheme.textSecondary,
                    height: 1.5,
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
