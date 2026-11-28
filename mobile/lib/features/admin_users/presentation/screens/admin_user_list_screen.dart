import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_users/presentation/providers/admin_user_provider.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

enum _UserAction { edit, activate, setInactive, block }

class AdminUserListScreen extends ConsumerStatefulWidget {
  const AdminUserListScreen({super.key});

  @override
  ConsumerState<AdminUserListScreen> createState() =>
      _AdminUserListScreenState();
}

class _AdminUserListScreenState extends ConsumerState<AdminUserListScreen> {
  static const _allStatuses = '__all_statuses__';
  final _searchController = TextEditingController();
  late final DateFormat _dateFormat;

  @override
  void initState() {
    super.initState();
    _dateFormat = AppVi.dateFormat('dd/MM/yyyy');
    Future.microtask(() => ref.read(adminUserProvider).initialize());
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _handleAction(UserModel user, _UserAction action) async {
    if (action == _UserAction.edit) {
      await context.push('/admin/users/${user.id}/edit');
      return;
    }

    final status = switch (action) {
      _UserAction.activate => 'active',
      _UserAction.setInactive => 'inactive',
      _UserAction.block => 'blocked',
      _UserAction.edit => user.status,
    };
    final updated = await ref.read(adminUserProvider).setStatus(user, status);
    if (!mounted) return;
    if (updated != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Đã cập nhật trạng thái của ${updated.fullName}.'),
        ),
      );
    } else {
      final error = ref.read(adminUserProvider).error;
      if (error != null) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(error)));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final provider = ref.watch(adminUserProvider);

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Quản lý người dùng')),
        body: const AppEmptyView(
          icon: Icons.admin_panel_settings_outlined,
          title: 'Chỉ dành cho quản trị viên',
          message: 'Khu vực này chỉ dành cho tài khoản quản trị.',
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: const Text('Quản lý người dùng'),
        actions: [
          IconButton(
            tooltip: 'Tải lại người dùng',
            onPressed: provider.isLoading ? null : provider.loadUsers,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => context.push('/admin/users/new'),
        icon: const Icon(Icons.person_add_alt_1),
        label: const Text('Thêm người dùng'),
      ),
      body: SafeArea(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 20, 10),
              child: SearchBar(
                controller: _searchController,
                hintText: 'Tìm tên, email hoặc số điện thoại',
                leading: const Icon(Icons.search),
                trailing: [
                  if (_searchController.text.isNotEmpty)
                    IconButton(
                      tooltip: 'Xóa tìm kiếm',
                      onPressed: () {
                        _searchController.clear();
                        setState(() {});
                        provider.applySearch('');
                      },
                      icon: const Icon(Icons.close),
                    ),
                ],
                onChanged: (_) => setState(() {}),
                onSubmitted: provider.applySearch,
              ),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 20),
              child: Row(
                children: [
                  Expanded(
                    child: SingleChildScrollView(
                      scrollDirection: Axis.horizontal,
                      child: Row(
                        children: [
                          _RoleChip(
                            label: 'Tất cả',
                            selected: provider.roleFilter == null,
                            onSelected: () => provider.applyRole(null),
                          ),
                          _RoleChip(
                            label: 'Khách hàng',
                            selected: provider.roleFilter == 'user',
                            onSelected: () => provider.applyRole('user'),
                          ),
                          _RoleChip(
                            label: 'Nhân viên vận hành',
                            selected: provider.roleFilter == 'operator',
                            onSelected: () => provider.applyRole('operator'),
                          ),
                          _RoleChip(
                            label: 'Quản trị viên',
                            selected: provider.roleFilter == 'admin',
                            onSelected: () => provider.applyRole('admin'),
                          ),
                        ],
                      ),
                    ),
                  ),
                  PopupMenuButton<String>(
                    tooltip: 'Lọc trạng thái tài khoản',
                    initialValue: provider.statusFilter ?? _allStatuses,
                    onSelected: (value) => provider.applyStatus(
                      value == _allStatuses ? null : value,
                    ),
                    itemBuilder: (_) => const [
                      PopupMenuItem(
                        value: _allStatuses,
                        child: Text('Tất cả trạng thái'),
                      ),
                      PopupMenuItem(value: 'active', child: Text('Hoạt động')),
                      PopupMenuItem(
                        value: 'inactive',
                        child: Text('Ngừng hoạt động'),
                      ),
                      PopupMenuItem(value: 'blocked', child: Text('Bị khóa')),
                    ],
                    child: Badge(
                      isLabelVisible: provider.statusFilter != null,
                      child: const Padding(
                        padding: EdgeInsets.all(10),
                        child: Icon(Icons.filter_list),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 4, 24, 4),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  '${AppVi.number(provider.total)} tài khoản',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
                ),
              ),
            ),
            if (provider.error != null && provider.users.isNotEmpty)
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 6, 20, 0),
                child: AppInlineMessage(message: provider.error!),
              ),
            const SizedBox(height: 6),
            Expanded(child: _buildBody(provider, auth.user!.id)),
          ],
        ),
      ),
    );
  }

  Widget _buildBody(AdminUserProvider provider, String currentUserId) {
    if (provider.isLoading && !provider.hasLoaded) {
      return const AppLoading(message: 'Đang tải tài khoản người dùng...');
    }
    if (provider.error != null && provider.users.isEmpty) {
      return AppErrorView(
        message: provider.error!,
        onRetry: provider.loadUsers,
      );
    }
    if (provider.users.isEmpty) {
      return const AppEmptyView(
        icon: Icons.people_outline,
        title: 'Không tìm thấy tài khoản',
        message: 'Không có người dùng phù hợp tìm kiếm và bộ lọc.',
      );
    }

    return RefreshIndicator(
      onRefresh: provider.loadUsers,
      child: ListView.separated(
        padding: const EdgeInsets.fromLTRB(20, 4, 20, 96),
        itemCount: provider.users.length,
        separatorBuilder: (_, __) => const SizedBox(height: 12),
        itemBuilder: (context, index) {
          final user = provider.users[index];
          return _UserCard(
            user: user,
            joinedLabel: _dateFormat.format(user.createdAt.toLocal()),
            isCurrentUser: user.id == currentUserId,
            isSubmitting: provider.isSubmitting,
            onAction: (action) => _handleAction(user, action),
          );
        },
      ),
    );
  }
}

class _RoleChip extends StatelessWidget {
  const _RoleChip({
    required this.label,
    required this.selected,
    required this.onSelected,
  });

  final String label;
  final bool selected;
  final VoidCallback onSelected;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: ChoiceChip(
        label: Text(label),
        selected: selected,
        onSelected: (_) => onSelected(),
      ),
    );
  }
}

class _UserCard extends StatelessWidget {
  const _UserCard({
    required this.user,
    required this.joinedLabel,
    required this.isCurrentUser,
    required this.isSubmitting,
    required this.onAction,
  });

  final UserModel user;
  final String joinedLabel;
  final bool isCurrentUser;
  final bool isSubmitting;
  final ValueChanged<_UserAction> onAction;

  String get _initials {
    final parts = user.fullName
        .trim()
        .split(RegExp(r'\s+'))
        .where((part) => part.isNotEmpty)
        .toList();
    if (parts.isEmpty) return '?';
    if (parts.length == 1) return parts.first[0].toUpperCase();
    return '${parts.first[0]}${parts.last[0]}'.toUpperCase();
  }

  String get _roleLabel => switch (user.role) {
    'admin' => 'Quản trị viên',
    'operator' => 'Nhân viên vận hành',
    _ => 'Khách hàng',
  };

  Color _statusColor() => switch (user.status) {
    'active' => Colors.green,
    'blocked' => Colors.red,
    _ => Colors.orange,
  };

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final statusColor = _statusColor();
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => onAction(_UserAction.edit),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              CircleAvatar(
                radius: 25,
                backgroundColor: theme.colorScheme.primaryContainer,
                child: Text(
                  _initials,
                  style: theme.textTheme.titleMedium?.copyWith(
                    color: theme.colorScheme.onPrimaryContainer,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
              const SizedBox(width: 13),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            user.fullName,
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                        if (isCurrentUser)
                          Text(
                            'BẠN',
                            style: theme.textTheme.labelSmall?.copyWith(
                              color: theme.colorScheme.primary,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                      ],
                    ),
                    const SizedBox(height: 3),
                    Text(
                      user.email,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                    if (user.phoneNumber?.isNotEmpty == true) ...[
                      const SizedBox(height: 2),
                      Text(user.phoneNumber!, style: theme.textTheme.bodySmall),
                    ],
                    const SizedBox(height: 10),
                    Wrap(
                      spacing: 7,
                      runSpacing: 7,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        _LabelBadge(
                          label: _roleLabel,
                          color: theme.colorScheme.primary,
                        ),
                        _LabelBadge(
                          label: AppVi.status(user.status),
                          color: statusColor,
                        ),
                        Text(
                          'Tham gia ngày $joinedLabel',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: theme.colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              PopupMenuButton<_UserAction>(
                enabled: !isSubmitting,
                tooltip: 'Thao tác tài khoản',
                onSelected: onAction,
                itemBuilder: (_) => [
                  const PopupMenuItem(
                    value: _UserAction.edit,
                    child: ListTile(
                      leading: Icon(Icons.edit_outlined),
                      title: Text('Sửa tài khoản'),
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                  PopupMenuItem(
                    value: _UserAction.activate,
                    enabled: user.status != 'active',
                    child: const ListTile(
                      leading: Icon(Icons.check_circle_outline),
                      title: Text('Kích hoạt'),
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                  PopupMenuItem(
                    value: _UserAction.setInactive,
                    enabled: !isCurrentUser && user.status != 'inactive',
                    child: const ListTile(
                      leading: Icon(Icons.pause_circle_outline),
                      title: Text('Ngừng hoạt động'),
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                  PopupMenuItem(
                    value: _UserAction.block,
                    enabled: !isCurrentUser && user.status != 'blocked',
                    child: const ListTile(
                      leading: Icon(Icons.block, color: Colors.red),
                      title: Text('Khóa tài khoản'),
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _LabelBadge extends StatelessWidget {
  const _LabelBadge({required this.label, required this.color});

  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: Theme.of(context).textTheme.labelSmall?.copyWith(
          color: color,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}
