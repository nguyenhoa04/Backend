import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/sessions/data/models/cabinet_live_telemetry_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

/// Displays the latest shopping session status and recent session history.
class SessionStatusScreen extends ConsumerStatefulWidget {
  const SessionStatusScreen({super.key});

  @override
  ConsumerState<SessionStatusScreen> createState() =>
      _SessionStatusScreenState();
}

class _SessionStatusScreenState extends ConsumerState<SessionStatusScreen> {
  late final DateFormat _dateTimeFormat;
  late final NumberFormat _currencyFormat;

  @override
  void initState() {
    super.initState();
    _dateTimeFormat = DateFormat('dd/MM/yyyy HH:mm');
    _currencyFormat = NumberFormat('#,###', 'vi_VN');
    WidgetsBinding.instance.addPostFrameCallback((_) => _bootstrap());
  }

  @override
  void dispose() {
    ref.read(sessionProvider).stopPolling();
    super.dispose();
  }

  Future<void> _bootstrap() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }

    final sessions = ref.read(sessionProvider);
    await sessions.loadSessions(userId: userId);
    sessions.startPolling(userId: userId);
  }

  Future<void> _refresh() async {
    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      return;
    }

    await ref.read(sessionProvider).refresh(userId: userId);
  }

  Color _statusColor(String status) {
    switch (status) {
      case 'completed':
        return Colors.green;
      case 'cancelled':
      case 'failed':
        return Colors.red;
      case 'authorized':
      case 'unlocked':
      case 'shopping':
      case 'pending_checkout':
        return Colors.orange;
      default:
        return Colors.grey;
    }
  }

  String _statusDescription(SessionModel session) {
    switch (session.status) {
      case 'authorized':
        return 'QR was accepted and the cabinet is preparing to unlock.';
      case 'unlocked':
        return 'The cabinet has been unlocked. The door can be opened.';
      case 'shopping':
        return 'Shopping is in progress. Polling will continue until checkout finishes.';
      case 'pending_checkout':
        return 'The cabinet has the cart result and checkout is pending.';
      case 'completed':
        return 'This session is complete.';
      case 'cancelled':
        return session.cancelReason ?? 'This session was cancelled.';
      case 'failed':
        return session.cancelReason ?? 'The session failed before completion.';
      default:
        return 'Waiting for the next backend update.';
    }
  }

  String _formatMoney(double amount) {
    return '${_currencyFormat.format(amount)} VND';
  }

  String _formatTime(DateTime? value) {
    if (value == null) {
      return 'Not available';
    }

    return _dateTimeFormat.format(value.toLocal());
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final sessions = ref.watch(sessionProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Session Status'),
        actions: [
          IconButton(
            onPressed: sessions.isRefreshing ? null : _refresh,
            tooltip: 'Refresh sessions',
            icon: sessions.isRefreshing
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
                message: 'Log in to view shopping sessions.',
              )
            : sessions.isLoading && !sessions.hasLoaded
            ? const AppLoading(message: 'Loading session status...')
            : sessions.error != null && !sessions.hasSessions
            ? AppErrorView(message: sessions.error!, onRetry: _bootstrap)
            : RefreshIndicator(
                onRefresh: _refresh,
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    if (sessions.currentSession != null)
                      _SessionOverviewCard(
                        session: sessions.currentSession!,
                        statusColor: _statusColor(
                          sessions.currentSession!.status,
                        ),
                        statusDescription: _statusDescription(
                          sessions.currentSession!,
                        ),
                        formatMoney: _formatMoney,
                        formatTime: _formatTime,
                      )
                    else
                      const AppEmptyView(
                        icon: Icons.shopping_bag_outlined,
                        message:
                            'No shopping sessions yet. A session will appear here after a QR code is scanned.',
                      ),
                    if (sessions.currentSession != null ||
                        sessions.liveTelemetry != null) ...[
                      const SizedBox(height: 16),
                      _LiveWeightCard(
                        telemetry: sessions.liveTelemetry,
                        formatMoney: _formatMoney,
                        formatTime: _formatTime,
                      ),
                    ],
                    if (sessions.currentSession != null) ...[
                      const SizedBox(height: 16),
                      _LiveTempCartCard(
                        cart: sessions.liveTempCart,
                        formatMoney: _formatMoney,
                        formatTime: _formatTime,
                      ),
                    ],
                    if (sessions.error != null && sessions.hasSessions) ...[
                      const SizedBox(height: 16),
                      AppInlineMessage(message: sessions.error!),
                    ],
                    if (sessions.currentSession != null) ...[
                      const SizedBox(height: 16),
                      _SessionTimelineCard(
                        session: sessions.currentSession!,
                        formatTime: _formatTime,
                      ),
                    ],
                    const SizedBox(height: 24),
                    Text(
                      'Recent sessions',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    if (!sessions.hasSessions)
                      const AppEmptyView(
                        icon: Icons.history,
                        message: 'No recent sessions to show.',
                      )
                    else
                      ...sessions.sessions.map(
                        (session) => Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: _SessionListTile(
                            session: session,
                            isSelected:
                                sessions.currentSession?.id == session.id,
                            statusColor: _statusColor(session.status),
                            formatMoney: _formatMoney,
                            formatTime: _formatTime,
                            onTap: () async {
                              ref.read(sessionProvider).selectSession(session);
                              await ref
                                  .read(sessionProvider)
                                  .loadSession(session.id, silent: true);
                            },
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

class _SessionOverviewCard extends StatelessWidget {
  final SessionModel session;
  final Color statusColor;
  final String statusDescription;
  final String Function(double) formatMoney;
  final String Function(DateTime?) formatTime;

  const _SessionOverviewCard({
    required this.session,
    required this.statusColor,
    required this.statusDescription,
    required this.formatMoney,
    required this.formatTime,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 10,
              runSpacing: 10,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 8,
                  ),
                  decoration: BoxDecoration(
                    color: statusColor.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(999),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.podcasts_outlined,
                        color: statusColor,
                        size: 18,
                      ),
                      const SizedBox(width: 6),
                      Text(
                        session.status.toUpperCase(),
                        style: theme.textTheme.labelLarge?.copyWith(
                          color: statusColor,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ],
                  ),
                ),
                if (session.isActive)
                  Text(
                    'Live updates enabled',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 16),
            Text(
              session.sessionCode,
              style: theme.textTheme.headlineSmall?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 6),
            Text(statusDescription, style: theme.textTheme.bodyMedium),
            const SizedBox(height: 20),
            Row(
              children: [
                Expanded(
                  child: _MetricTile(
                    label: 'Cabinet',
                    value: session.cabinetCode ?? 'N/A',
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _MetricTile(
                    label: 'Total amount',
                    value: formatMoney(session.totalAmount),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: _MetricTile(
                    label: 'Opened',
                    value: formatTime(session.openedAt),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _MetricTile(
                    label: 'Completed',
                    value: formatTime(session.completedAt),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _SessionTimelineCard extends StatelessWidget {
  final SessionModel session;
  final String Function(DateTime?) formatTime;

  const _SessionTimelineCard({required this.session, required this.formatTime});

  bool _isReached(String stepStatus) {
    const order = <String>[
      'created',
      'authorized',
      'unlocked',
      'shopping',
      'pending_checkout',
      'completed',
    ];

    final currentIndex = order.indexOf(session.status);
    final stepIndex = order.indexOf(stepStatus);

    if (currentIndex == -1 || stepIndex == -1) {
      return false;
    }

    return currentIndex >= stepIndex;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final steps = <_TimelineStep>[
      _TimelineStep(
        label: 'Authorized',
        detail: 'QR accepted by backend',
        reached: _isReached('authorized'),
        timestamp: formatTime(session.createdAt),
      ),
      _TimelineStep(
        label: 'Unlocked',
        detail: 'Cabinet unlock sequence',
        reached: _isReached('unlocked'),
        timestamp: formatTime(session.openedAt),
      ),
      _TimelineStep(
        label: 'Shopping',
        detail: 'Door opened / items selected',
        reached: _isReached('shopping'),
        timestamp: formatTime(session.openedAt),
      ),
      _TimelineStep(
        label: 'Checkout',
        detail: 'Waiting for final cart',
        reached: _isReached('pending_checkout'),
        timestamp: formatTime(session.closedAt),
      ),
      _TimelineStep(
        label: 'Completed',
        detail: 'Session finalized',
        reached: _isReached('completed'),
        timestamp: formatTime(session.completedAt),
      ),
    ];

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Timeline',
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 16),
            ...steps.map(
              (step) => Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      width: 14,
                      height: 14,
                      margin: const EdgeInsets.only(top: 4),
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: step.reached
                            ? theme.colorScheme.primary
                            : theme.colorScheme.outlineVariant,
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            step.label,
                            style: theme.textTheme.titleSmall?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(step.detail),
                          const SizedBox(height: 2),
                          Text(
                            step.timestamp,
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: theme.colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ],
                      ),
                    ),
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

class _SessionListTile extends StatelessWidget {
  final SessionModel session;
  final bool isSelected;
  final Color statusColor;
  final String Function(double) formatMoney;
  final String Function(DateTime?) formatTime;
  final VoidCallback onTap;

  const _SessionListTile({
    required this.session,
    required this.isSelected,
    required this.statusColor,
    required this.formatMoney,
    required this.formatTime,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Material(
      color: isSelected
          ? theme.colorScheme.primaryContainer.withValues(alpha: 0.35)
          : theme.colorScheme.surface,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(
            children: [
              CircleAvatar(
                backgroundColor: statusColor.withValues(alpha: 0.15),
                child: Icon(Icons.shopping_bag_outlined, color: statusColor),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      session.sessionCode,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${session.status.toUpperCase()} • ${session.cabinetCode ?? 'N/A'}',
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      formatTime(session.createdAt),
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 12),
              Text(
                formatMoney(session.totalAmount),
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

class _MetricTile extends StatelessWidget {
  final String label;
  final String value;

  const _MetricTile({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(16),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: theme.textTheme.labelLarge?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            value,
            style: theme.textTheme.titleSmall?.copyWith(
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
      ),
    );
  }
}

class _LiveWeightCard extends StatelessWidget {
  final CabinetLiveTelemetryModel? telemetry;
  final String Function(double) formatMoney;
  final String Function(DateTime?) formatTime;

  const _LiveWeightCard({
    required this.telemetry,
    required this.formatMoney,
    required this.formatTime,
  });

  String _formatWeight(double? value) {
    if (value == null) {
      return 'No data';
    }
    return '${value.toStringAsFixed(2)} g';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final estimate = telemetry?.estimatedItem;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Live Weight',
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              telemetry == null
                  ? 'Waiting for Raspberry Pi telemetry...'
                  : 'Raw loadcell telemetry from the cabinet. Demo mode works even without an active session.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: _MetricTile(
                    label: 'Current weight',
                    value: _formatWeight(telemetry?.currentWeightG),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _MetricTile(
                    label: 'Stable weight',
                    value: _formatWeight(telemetry?.stableWeightG),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: _MetricTile(
                    label: 'Baseline',
                    value: _formatWeight(telemetry?.baselineWeightG),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _MetricTile(
                    label: 'Updated',
                    value: telemetry == null
                        ? 'No data'
                        : formatTime(telemetry!.updatedAt),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            if (estimate == null)
              const AppInlineMessage(
                tone: AppInlineMessageTone.info,
                message:
                    'No demo price match yet. Put a product with a supported demo weight on the loadcell to see an estimated price.',
              )
            else
              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: theme.colorScheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      estimate.name,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      'Estimated from weight match ${estimate.matchedWeightG.toStringAsFixed(2)} g '
                      '(residual ${estimate.residualG.toStringAsFixed(2)} g)',
                      style: theme.textTheme.bodyMedium,
                    ),
                    const SizedBox(height: 12),
                    Row(
                      children: [
                        Expanded(
                          child: _MetricTile(
                            label: 'Quantity',
                            value: estimate.quantity.toString(),
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: _MetricTile(
                            label: 'Estimated price',
                            value: formatMoney(estimate.estimatedTotalPrice),
                          ),
                        ),
                      ],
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

class _LiveTempCartCard extends StatelessWidget {
  final LiveTempCartModel? cart;
  final String Function(double) formatMoney;
  final String Function(DateTime?) formatTime;

  const _LiveTempCartCard({
    required this.cart,
    required this.formatMoney,
    required this.formatTime,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Temporary Cart',
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              cart == null
                  ? 'Waiting for Raspberry Pi to infer temporary cart items...'
                  : 'Latest temporary cart snapshot inferred from loadcell deltas.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: _MetricTile(
                    label: 'Item count',
                    value: cart?.totalQuantity.toString() ?? '0',
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _MetricTile(
                    label: 'Subtotal',
                    value: cart == null ? '0 VND' : formatMoney(cart!.subtotal),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            _MetricTile(
              label: 'Updated',
              value: cart == null ? 'No data' : formatTime(cart!.updatedAt),
            ),
            const SizedBox(height: 16),
            if (cart == null || cart!.items.isEmpty)
              const AppInlineMessage(
                tone: AppInlineMessageTone.info,
                message:
                    'No inferred items yet. Start a session first, then put an object on the loadcell whose weight delta matches your configured demo product.',
              )
            else
              ...cart!.items.map(
                (item) => Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: Container(
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: theme.colorScheme.surfaceContainerHighest,
                      borderRadius: BorderRadius.circular(16),
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                item.name,
                                style: theme.textTheme.titleSmall?.copyWith(
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              const SizedBox(height: 4),
                              Text(
                                '${item.quantity} x ${formatMoney(item.unitPrice)} • ${item.unitWeightGrams.toStringAsFixed(2)} g',
                                style: theme.textTheme.bodyMedium?.copyWith(
                                  color: theme.colorScheme.onSurfaceVariant,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(width: 12),
                        Text(
                          formatMoney(item.subtotal),
                          style: theme.textTheme.titleSmall?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _TimelineStep {
  final String label;
  final String detail;
  final bool reached;
  final String timestamp;

  const _TimelineStep({
    required this.label,
    required this.detail,
    required this.reached,
    required this.timestamp,
  });
}
