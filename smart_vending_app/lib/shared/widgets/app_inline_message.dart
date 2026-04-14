import 'package:flutter/material.dart';

enum AppInlineMessageTone { error, success, info }

/// Shared inline message banner for non-blocking feedback inside forms/screens.
class AppInlineMessage extends StatelessWidget {
  final String message;
  final AppInlineMessageTone tone;

  const AppInlineMessage({
    super.key,
    required this.message,
    this.tone = AppInlineMessageTone.error,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final meta = switch (tone) {
      AppInlineMessageTone.error => (
        icon: Icons.error_outline,
        background: theme.colorScheme.errorContainer,
        foreground: theme.colorScheme.error,
      ),
      AppInlineMessageTone.success => (
        icon: Icons.check_circle_outline,
        background: Colors.green.withValues(alpha: 0.12),
        foreground: Colors.green.shade700,
      ),
      AppInlineMessageTone.info => (
        icon: Icons.info_outline,
        background: theme.colorScheme.primary.withValues(alpha: 0.1),
        foreground: theme.colorScheme.primary,
      ),
    };

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: meta.background,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Icon(meta.icon, size: 18, color: meta.foreground),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              message,
              style: theme.textTheme.bodySmall?.copyWith(
                color: meta.foreground,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
