import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

/// User profile screen with current user information and logout action.
class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});

  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen> {
  late final DateFormat _dateFormat;

  @override
  void initState() {
    super.initState();
    _dateFormat = AppVi.dateFormat('dd/MM/yyyy');
    WidgetsBinding.instance.addPostFrameCallback(
      (_) => _refreshProfileIfNeeded(),
    );
  }

  Future<void> _refreshProfileIfNeeded() async {
    final auth = ref.read(authProvider);
    if (auth.user == null) {
      return;
    }

    await auth.refreshProfile();
  }

  Future<void> _refreshProfile() async {
    await ref.read(authProvider).refreshProfile();
  }

  Color _statusColor(String status) {
    switch (status) {
      case 'active':
        return Colors.green;
      case 'blocked':
        return Colors.red;
      default:
        return Colors.orange;
    }
  }

  String _buildInitials(String name) {
    final parts = name
        .trim()
        .split(RegExp(r'\s+'))
        .where((part) => part.isNotEmpty)
        .toList();

    if (parts.isEmpty) {
      return '?';
    }

    if (parts.length == 1) {
      return parts.first.substring(0, 1).toUpperCase();
    }

    return '${parts.first.substring(0, 1)}${parts.last.substring(0, 1)}'
        .toUpperCase();
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final user = auth.user;
    final statusColor = _statusColor(user?.status ?? '');

    return Scaffold(
      appBar: AppBar(
        title: const Text('Tài khoản'),
        actions: [
          IconButton(
            onPressed: auth.isLoading ? null : _refreshProfile,
            tooltip: 'Tải lại tài khoản',
            icon: auth.isLoading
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
        child: user == null
            ? auth.isLoading
                  ? const AppLoading(message: 'Đang tải thông tin tài khoản...')
                  : auth.error != null
                  ? AppErrorView(message: auth.error!, onRetry: _refreshProfile)
                  : const AppEmptyView(
                      icon: Icons.person_outline,
                      message: 'Chưa có thông tin người dùng.',
                    )
            : RefreshIndicator(
                onRefresh: _refreshProfile,
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          children: [
                            CircleAvatar(
                              radius: 42,
                              backgroundColor: Theme.of(
                                context,
                              ).colorScheme.primary,
                              child: Text(
                                _buildInitials(user.fullName),
                                style: const TextStyle(
                                  fontSize: 28,
                                  fontWeight: FontWeight.bold,
                                  color: Colors.white,
                                ),
                              ),
                            ),
                            const SizedBox(height: 16),
                            Text(
                              user.fullName,
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.headlineSmall
                                  ?.copyWith(fontWeight: FontWeight.bold),
                            ),
                            const SizedBox(height: 6),
                            Text(
                              user.email,
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.bodyMedium
                                  ?.copyWith(
                                    color: Theme.of(
                                      context,
                                    ).colorScheme.onSurfaceVariant,
                                  ),
                            ),
                            const SizedBox(height: 12),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 12,
                                vertical: 8,
                              ),
                              decoration: BoxDecoration(
                                color: statusColor.withValues(alpha: 0.12),
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Text(
                                AppVi.status(user.status),
                                style: Theme.of(context).textTheme.labelLarge
                                    ?.copyWith(
                                      color: statusColor,
                                      fontWeight: FontWeight.w700,
                                    ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    if (auth.error != null) ...[
                      const SizedBox(height: 16),
                      AppInlineMessage(message: auth.error!),
                    ],
                    const SizedBox(height: 24),
                    Text(
                      'Thông tin tài khoản',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    _ProfileInfoCard(
                      items: [
                        _ProfileInfoItem(
                          icon: Icons.badge_outlined,
                          label: 'Mã người dùng',
                          value: user.id,
                        ),
                        _ProfileInfoItem(
                          icon: Icons.phone_outlined,
                          label: 'Số điện thoại',
                          value: user.phoneNumber?.trim().isNotEmpty == true
                              ? user.phoneNumber!
                              : 'Chưa cung cấp',
                        ),
                        _ProfileInfoItem(
                          icon: Icons.calendar_today_outlined,
                          label: 'Ngày tham gia',
                          value: _dateFormat.format(user.createdAt.toLocal()),
                        ),
                        _ProfileInfoItem(
                          icon: Icons.update_outlined,
                          label: 'Cập nhật gần nhất',
                          value: _dateFormat.format(user.updatedAt.toLocal()),
                        ),
                      ],
                    ),
                    const SizedBox(height: 24),
                    SizedBox(
                      width: double.infinity,
                      child: ElevatedButton.icon(
                        onPressed: () async {
                          await ref.read(authProvider).logout();
                          if (context.mounted) {
                            context.go('/login');
                          }
                        },
                        icon: const Icon(Icons.logout),
                        label: const Text('Đăng xuất'),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: Colors.red.shade600,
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

class _ProfileInfoCard extends StatelessWidget {
  final List<_ProfileInfoItem> items;

  const _ProfileInfoCard({required this.items});

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          children: items
              .map(
                (item) => ListTile(
                  leading: Icon(
                    item.icon,
                    color: Theme.of(context).colorScheme.primary,
                  ),
                  title: Text(item.label),
                  subtitle: Text(item.value),
                ),
              )
              .toList(),
        ),
      ),
    );
  }
}

class _ProfileInfoItem {
  final IconData icon;
  final String label;
  final String value;

  const _ProfileInfoItem({
    required this.icon,
    required this.label,
    required this.value,
  });
}
