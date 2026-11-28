import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/unlock_error_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/qr_scan/data/models/registration_qr_validation_model.dart';
import 'package:smart_vending_app/features/qr_scan/data/models/scanned_qr_content.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';

/// Confirmation screen shown after a QR code is parsed successfully.
class QrResultScreen extends ConsumerWidget {
  const QrResultScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final scanState = ref.watch(qrScanProvider);
    final auth = ref.watch(authProvider);
    final content = scanState.lastScan;
    final theme = Theme.of(context);

    if (content == null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (context.mounted) {
          context.go('/qr-scan');
        }
      });
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }

    return Scaffold(
      appBar: AppBar(title: const Text('Đã nhận mã QR')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            Center(
              child: Container(
                width: 84,
                height: 84,
                decoration: BoxDecoration(
                  color: _accentColor(content, theme).withValues(alpha: 0.12),
                  shape: BoxShape.circle,
                ),
                child: Icon(
                  _headerIcon(content),
                  color: _accentColor(content, theme),
                  size: 40,
                ),
              ),
            ),
            const SizedBox(height: 20),
            Text(
              content.typeLabel,
              textAlign: TextAlign.center,
              style: theme.textTheme.headlineSmall?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              _subtitle(content, auth.isLoggedIn),
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 24),
            _DetailsCard(
              content: content,
              validation: scanState.registrationValidation,
            ),
            if (_showAuthHint(content, auth.isLoggedIn)) ...[
              const SizedBox(height: 16),
              AppInlineMessage(
                message: content.isCabinetAccess
                    ? 'Vui lòng đăng nhập trước khi tiếp tục mở tủ.'
                    : 'Bạn đã đăng nhập. Hãy đăng xuất trước nếu muốn đăng ký tài khoản khác.',
                tone: AppInlineMessageTone.info,
              ),
            ],
            if (auth.isLoggedIn) const UnlockErrorCard(),
            if (scanState.error != null) ...[
              const SizedBox(height: 16),
              AppInlineMessage(message: scanState.error!),
            ],
            const SizedBox(height: 24),
            ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 52),
              child: ElevatedButton.icon(
                onPressed: scanState.isProcessing
                    ? null
                    : () => _handlePrimaryAction(
                        context,
                        ref,
                        content,
                        isLoggedIn: auth.isLoggedIn,
                      ),
                icon: scanState.isProcessing
                    ? const SizedBox(
                        height: 20,
                        width: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Colors.white,
                        ),
                      )
                    : Icon(_primaryButtonIcon(content, auth.isLoggedIn)),
                label: Text(
                  scanState.isProcessing
                      ? 'Đang xử lý...'
                      : _primaryButtonLabel(content, auth.isLoggedIn),
                ),
              ),
            ),
            const SizedBox(height: 12),
            SizedBox(
              width: double.infinity,
              height: 48,
              child: OutlinedButton.icon(
                onPressed: scanState.isProcessing
                    ? null
                    : () {
                        ref.read(qrScanProvider).clear();
                        context.go('/qr-scan');
                      },
                icon: const Icon(Icons.qr_code_scanner),
                label: const Text('Quét mã QR khác'),
              ),
            ),
            const SizedBox(height: 20),
            ExpansionTile(
              title: Text(
                'Dữ liệu mã QR gốc',
                style: theme.textTheme.labelLarge?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              children: [
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(16),
                  decoration: BoxDecoration(
                    color: theme.colorScheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: SelectableText(
                    content.rawValue,
                    style: theme.textTheme.bodySmall?.copyWith(
                      fontFamily: 'monospace',
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Color _accentColor(ScannedQrContent content, ThemeData theme) {
    return content.isCabinetAccess ? theme.colorScheme.primary : Colors.blue;
  }

  IconData _headerIcon(ScannedQrContent content) {
    return content.isCabinetAccess
        ? Icons.meeting_room_outlined
        : Icons.person_add_alt_1_outlined;
  }

  String _subtitle(ScannedQrContent content, bool isLoggedIn) {
    if (content.isCabinetAccess) {
      return isLoggedIn
          ? 'Xác nhận tủ này để gửi yêu cầu mở khóa.'
          : 'Mã QR này dùng để mở tủ bằng tài khoản hiện có. Vui lòng đăng nhập để tiếp tục.';
    }

    return isLoggedIn
        ? 'Mã QR đăng ký này dành cho tài khoản mới.'
        : 'Xác minh mã QR đăng ký với máy chủ trước khi mở biểu mẫu đăng ký.';
  }

  bool _showAuthHint(ScannedQrContent content, bool isLoggedIn) {
    return (content.isCabinetAccess && !isLoggedIn) ||
        (content.isRegister && isLoggedIn);
  }

  IconData _primaryButtonIcon(ScannedQrContent content, bool isLoggedIn) {
    if (content.isCabinetAccess) {
      return isLoggedIn ? Icons.lock_open_outlined : Icons.login_outlined;
    }

    return isLoggedIn
        ? Icons.arrow_back_outlined
        : Icons.app_registration_outlined;
  }

  String _primaryButtonLabel(ScannedQrContent content, bool isLoggedIn) {
    if (content.isCabinetAccess) {
      return isLoggedIn ? 'Yêu cầu mở khóa tủ' : 'Đăng nhập để tiếp tục';
    }

    return isLoggedIn ? 'Về trang chủ' : 'Mở đăng ký';
  }

  Future<void> _handlePrimaryAction(
    BuildContext context,
    WidgetRef ref,
    ScannedQrContent content, {
    required bool isLoggedIn,
  }) async {
    if (content.isCabinetAccess) {
      if (content.cabinetCode == null) {
        ref.read(qrScanProvider).setError('Mã QR mở tủ thiếu mã định danh tủ.');
        return;
      }

      if (!isLoggedIn) {
        final loginUri = Uri(
          path: '/login',
          queryParameters: {
            'redirect': 'cabinet-unlock',
            'cabinet_code': content.cabinetCode!,
          },
        );
        ref.read(qrScanProvider).clear();
        context.go(loginUri.toString());
        return;
      }

      final scanProvider = ref.read(qrScanProvider);
      scanProvider.setProcessing(true);
      try {
        final session = await ref
            .read(sessionProvider)
            .requestUnlock(content.cabinetCode!);
        scanProvider.clear();
        if (!context.mounted) return;
        context.go(session == null ? '/sessions' : '/home');
      } on AppException catch (error) {
        scanProvider.setError(error.message);
      } finally {
        scanProvider.setProcessing(false);
      }
      return;
    }

    if (!content.isRegister) return;

    if (isLoggedIn) {
      ref.read(qrScanProvider).clear();
      context.go('/home');
      return;
    }

    final validation = await ref.read(qrScanProvider).validateRegistrationQr();
    if (validation == null || !context.mounted) return;

    if (!validation.valid ||
        !validation.canRegister ||
        validation.context == null) {
      ref
          .read(qrScanProvider)
          .setError(
            validation.message.isEmpty
                ? 'Không thể xác minh mã QR đăng ký.'
                : AppVi.errorMessage(
                    validation.message,
                    fallback: 'Mã QR không còn khả dụng. Vui lòng quét lại.',
                  ),
          );
      return;
    }

    final uri = Uri(
      path: '/login',
      queryParameters: {
        'mode': 'register',
        if (content.inviteCode != null) 'invite_code': content.inviteCode!,
        'registration_token': validation.context!.token,
        if (validation.context!.cabinetCode != null)
          'cabinet_ref': validation.context!.cabinetCode!,
        if (validation.context!.cabinetName != null)
          'cabinet_name': validation.context!.cabinetName!,
        'validation_message': validation.message,
        'validated_registration_qr': 'true',
      },
    );

    ref.read(qrScanProvider).clear();
    context.go(uri.toString());
  }
}

class _DetailsCard extends StatelessWidget {
  const _DetailsCard({required this.content, required this.validation});

  final ScannedQrContent content;
  final RegistrationQrValidationModel? validation;

  @override
  Widget build(BuildContext context) {
    final rows = <({IconData icon, String label, String value})>[
      if (content.cabinetCode != null)
        (
          icon: Icons.kitchen_outlined,
          label: 'Mã tủ',
          value: content.cabinetCode!,
        ),
      if (content.accessToken != null)
        (
          icon: Icons.vpn_key_outlined,
          label: 'Mã truy cập',
          value: content.accessToken!,
        ),
      if (content.inviteCode != null)
        (
          icon: Icons.card_membership_outlined,
          label: 'Mã mời',
          value: content.inviteCode!,
        ),
      if (content.registrationToken != null)
        (
          icon: Icons.verified_user_outlined,
          label: 'Mã đăng ký',
          value: content.registrationToken!,
        ),
      if (content.cabinetRef != null)
        (
          icon: Icons.storefront_outlined,
          label: 'Mã tham chiếu tủ',
          value: content.cabinetRef!,
        ),
      if (validation?.context?.cabinetName != null)
        (
          icon: Icons.badge_outlined,
          label: 'Tên tủ',
          value: validation!.context!.cabinetName!,
        ),
      if (validation?.context?.expiresAt != null)
        (
          icon: Icons.schedule_outlined,
          label: 'Hết hạn lúc',
          value: AppVi.dateFormat(
            'dd/MM/yyyy HH:mm',
          ).format(validation!.context!.expiresAt!.toLocal()),
        ),
      if (validation != null)
        (
          icon: Icons.verified_outlined,
          label: 'Xác minh từ máy chủ',
          value: AppVi.errorMessage(
            validation!.message,
            fallback: validation!.valid
                ? 'Mã QR đã được máy chủ xác minh.'
                : 'Mã QR chưa được xác minh.',
          ),
        ),
      ...content.metadata.entries.map(
        (entry) =>
            (icon: Icons.info_outline, label: entry.key, value: entry.value),
      ),
    ];

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Dữ liệu đã nhận',
              style: Theme.of(
                context,
              ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 16),
            ...rows.indexed.expand((entry) {
              final index = entry.$1;
              final row = entry.$2;
              return [
                _DetailRow(icon: row.icon, label: row.label, value: row.value),
                if (index < rows.length - 1) const Divider(height: 24),
              ];
            }),
          ],
        ),
      ),
    );
  }
}

class _DetailRow extends StatelessWidget {
  const _DetailRow({
    required this.icon,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 20, color: theme.colorScheme.primary),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                label,
                style: theme.textTheme.labelLarge?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                value,
                style: theme.textTheme.bodyLarge?.copyWith(
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
