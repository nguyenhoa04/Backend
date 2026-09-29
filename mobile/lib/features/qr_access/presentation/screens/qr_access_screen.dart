import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/qr_access/presentation/providers/qr_access_provider.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

/// QR access screen — request a short-lived access token from the backend
/// and render it as a QR code for the cabinet scanner.
class QrAccessScreen extends ConsumerStatefulWidget {
  final String? initialCabinetCode;
  final bool autoGenerate;
  final String? entrySource;

  const QrAccessScreen({
    super.key,
    this.initialCabinetCode,
    this.autoGenerate = false,
    this.entrySource,
  });

  @override
  ConsumerState<QrAccessScreen> createState() => _QrAccessScreenState();
}

class _QrAccessScreenState extends ConsumerState<QrAccessScreen> {
  late final TextEditingController _cabinetCodeCtrl;
  late final QrAccessProvider _qrAccess;

  @override
  void initState() {
    super.initState();
    _qrAccess = ref.read(qrAccessProvider);
    _cabinetCodeCtrl = TextEditingController(
      text: widget.initialCabinetCode ?? 'CAB-SES-001',
    );

    if (widget.autoGenerate) {
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        if (!mounted) return;
        ref.read(qrAccessProvider).clear();
        await _generate();
      });
    } else {
      // Re-entering the screen: restart timers paused by a previous dispose.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        _qrAccess.resumeTimers();
      });
    }
  }

  @override
  void dispose() {
    // Stop the 1s countdown and 3s polling while the screen is not shown.
    _qrAccess.pauseTimers();
    _cabinetCodeCtrl.dispose();
    super.dispose();
  }

  Future<void> _generate() async {
    FocusScope.of(context).unfocus();

    final cabinetCode = _cabinetCodeCtrl.text.trim();
    if (cabinetCode.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Enter a cabinet code to request a QR token.'),
        ),
      );
      return;
    }

    final userId = ref.read(authProvider).user?.id;
    if (userId == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('You need to be logged in to generate a QR code.'),
        ),
      );
      return;
    }

    await _qrAccess.generateToken(userId: userId, cabinetCode: cabinetCode);

    // The screen may have been closed while the request was in flight.
    if (!mounted) _qrAccess.pauseTimers();
  }

  Future<void> _refreshToken() async {
    await ref.read(qrAccessProvider).refreshTokenStatus();
  }

  @override
  Widget build(BuildContext context) {
    // Watch everything except the per-second countdown, which is rendered by
    // [_QrCountdownText] so the QR image is not rebuilt every tick.
    ref.watch(
      qrAccessProvider.select(
        (q) => (
          q.isLoading,
          q.isRefreshing,
          q.error,
          q.token?.token,
          q.token?.cabinetCode,
          q.token?.statusLabel,
          q.hasValidToken,
          q.isExpired,
          q.isUsed,
        ),
      ),
    );
    final qr = ref.read(qrAccessProvider);
    final theme = Theme.of(context);

    return Scaffold(
      appBar: AppBar(
        title: const Text('QR Access'),
        actions: [
          if (qr.hasToken)
            IconButton(
              icon: qr.isRefreshing
                  ? const SizedBox(
                      height: 18,
                      width: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.refresh),
              tooltip: 'Refresh QR status',
              onPressed: qr.isRefreshing ? null : _refreshToken,
            ),
        ],
      ),
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: qr.hasToken ? _refreshToken : _generate,
          child: ListView(
            padding: const EdgeInsets.all(24),
            children: [
              Text(
                'Request cabinet access',
                style: theme.textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                widget.entrySource == 'registration_qr'
                    ? 'Your account is ready. Generate a short-lived QR token and present it to the cabinet scanner.'
                    : 'Generate a short-lived QR token from the backend and show it to the cabinet scanner.',
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 24),
              if (widget.entrySource != null) ...[
                AppInlineMessage(
                  message: widget.entrySource == 'cabinet_qr_scan'
                      ? 'Cabinet QR detected. The cabinet code was filled automatically.'
                      : widget.entrySource == 'registration_qr'
                      ? 'Registration completed from QR context. Continue by showing this QR token to the cabinet scanner.'
                      : 'Continue the QR access flow.',
                  tone: AppInlineMessageTone.info,
                ),
                const SizedBox(height: 16),
              ],
              TextFormField(
                controller: _cabinetCodeCtrl,
                textInputAction: TextInputAction.done,
                decoration: const InputDecoration(
                  labelText: 'Cabinet Code',
                  prefixIcon: Icon(Icons.kitchen_outlined),
                  hintText: 'e.g. CAB-SES-001',
                ),
                onFieldSubmitted: (_) => _generate(),
              ),
              const SizedBox(height: 16),
              SizedBox(
                width: double.infinity,
                height: 48,
                child: ElevatedButton.icon(
                  onPressed: qr.isLoading ? null : _generate,
                  icon: qr.isLoading
                      ? const SizedBox(
                          height: 20,
                          width: 20,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: Colors.white,
                          ),
                        )
                      : const Icon(Icons.qr_code_2),
                  label: Text(
                    qr.isLoading
                        ? 'Requesting token...'
                        : qr.hasToken
                        ? 'Request new QR token'
                        : 'Generate QR code',
                  ),
                ),
              ),
              const SizedBox(height: 24),
              if (qr.isLoading && !qr.hasToken)
                const AppLoading(message: 'Requesting QR token...')
              else if (qr.hasError && !qr.hasToken)
                AppErrorView(message: qr.error!, onRetry: _generate)
              else if (!qr.hasToken)
                const AppEmptyView(
                  icon: Icons.qr_code_2,
                  message:
                      'No QR token yet. Enter a cabinet code and generate one.',
                )
              else
                _QrResultCard(
                  tokenValue: qr.token!.token,
                  cabinetCode: qr.token!.cabinetCode,
                  statusLabel: qr.token!.statusLabel,
                  isValid: qr.hasValidToken,
                  isUsed: qr.isUsed,
                  isExpired: qr.isExpired,
                  isRefreshing: qr.isRefreshing,
                ),
              if (qr.hasError && qr.hasToken) ...[
                const SizedBox(height: 16),
                AppInlineMessage(message: qr.error!),
              ],
              if (qr.isUsed) ...[
                const SizedBox(height: 16),
                SizedBox(
                  width: double.infinity,
                  child: OutlinedButton.icon(
                    onPressed: () => context.push('/sessions'),
                    icon: const Icon(Icons.shopping_bag_outlined),
                    label: const Text('View session status'),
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

class _QrResultCard extends StatelessWidget {
  final String tokenValue;
  final String cabinetCode;
  final String statusLabel;
  final bool isValid;
  final bool isUsed;
  final bool isExpired;
  final bool isRefreshing;

  const _QrResultCard({
    required this.tokenValue,
    required this.cabinetCode,
    required this.statusLabel,
    required this.isValid,
    required this.isUsed,
    required this.isExpired,
    required this.isRefreshing,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    final Color statusColor;
    final IconData statusIcon;
    final String helperText;

    if (isUsed) {
      statusColor = Colors.blue;
      statusIcon = Icons.check_circle_outline;
      helperText =
          'The cabinet scanner consumed this QR token. The shopping session should be available shortly.';
    } else if (isExpired) {
      statusColor = theme.colorScheme.error;
      statusIcon = Icons.timer_off_outlined;
      helperText =
          'This QR token is no longer valid. Request a fresh token to try again.';
    } else {
      statusColor = theme.colorScheme.primary;
      statusIcon = Icons.qr_code_scanner;
      helperText =
          'Present this QR code to the cabinet scanner before the countdown reaches zero.';
    }

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Wrap(
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      _StatusChip(
                        color: statusColor,
                        icon: statusIcon,
                        label: statusLabel.toUpperCase(),
                      ),
                      if (isRefreshing)
                        const SizedBox(
                          height: 18,
                          width: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                    ],
                  ),
                ),
                if (!isUsed)
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      const _QrCountdownText(),
                      Text(
                        'remaining',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ],
                  ),
              ],
            ),
            const SizedBox(height: 16),
            Text(
              'Cabinet $cabinetCode',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 8),
            Text(helperText, style: theme.textTheme.bodyMedium),
            const SizedBox(height: 20),
            Center(
              child: Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: Colors.white,
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(color: theme.dividerColor),
                ),
                child: Opacity(
                  opacity: isExpired ? 0.45 : 1,
                  child: QrImageView(
                    data: tokenValue,
                    size: 220,
                    eyeStyle: QrEyeStyle(
                      color: statusColor,
                      eyeShape: QrEyeShape.square,
                    ),
                    dataModuleStyle: QrDataModuleStyle(
                      color: theme.colorScheme.onSurface,
                      dataModuleShape: QrDataModuleShape.square,
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(height: 20),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: theme.colorScheme.surfaceContainerHighest,
                borderRadius: BorderRadius.circular(16),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Raw token',
                    style: theme.textTheme.labelLarge?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                  const SizedBox(height: 8),
                  SelectableText(
                    tokenValue,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontFamily: 'monospace',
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

/// Countdown label that rebuilds on its own every second, independently of
/// the rest of the QR card.
class _QrCountdownText extends ConsumerWidget {
  const _QrCountdownText();

  String _formatTime(int seconds) {
    final minutes = seconds ~/ 60;
    final remainder = seconds % 60;
    return '${minutes.toString().padLeft(2, '0')}:${remainder.toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final remainingSeconds = ref.watch(
      qrAccessProvider.select((q) => q.remainingSeconds),
    );

    return Text(
      _formatTime(remainingSeconds),
      style: Theme.of(context).textTheme.titleLarge?.copyWith(
        fontWeight: FontWeight.bold,
      ),
    );
  }
}

class _StatusChip extends StatelessWidget {
  final Color color;
  final IconData icon;
  final String label;

  const _StatusChip({
    required this.color,
    required this.icon,
    required this.label,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, color: color, size: 18),
          const SizedBox(width: 6),
          Text(
            label,
            style: Theme.of(context).textTheme.labelLarge?.copyWith(
              color: color,
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
      ),
    );
  }
}
