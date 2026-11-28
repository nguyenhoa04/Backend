import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/admin_cabinet_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class AdminCabinetListScreen extends ConsumerStatefulWidget {
  const AdminCabinetListScreen({super.key});

  @override
  ConsumerState<AdminCabinetListScreen> createState() =>
      _AdminCabinetListScreenState();
}

class _AdminCabinetListScreenState
    extends ConsumerState<AdminCabinetListScreen> {
  @override
  void initState() {
    super.initState();
    Future.microtask(_load);
  }

  Future<void> _load({bool refresh = false}) async {
    await ref.read(adminInventoryProvider).loadCabinets(refresh: refresh);
  }

  Color _statusColor(String status) {
    switch (status) {
      case 'active':
        return Colors.green;
      case 'maintenance':
        return Colors.orange;
      default:
        return Colors.red;
    }
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final adminInventory = ref.watch(adminInventoryProvider);

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Quản lý bổ sung hàng')),
        body: const AppEmptyView(
          icon: Icons.admin_panel_settings_outlined,
          title: 'Chỉ dành cho quản trị viên',
          message: 'Khu vực này chỉ dành cho tài khoản quản trị.',
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: const Text('Quản lý tủ'),
        actions: [
          IconButton(
            onPressed: adminInventory.isCabinetsLoading
                ? null
                : () => _load(refresh: true),
            tooltip: 'Tải lại danh sách tủ',
            icon: adminInventory.isCabinetsLoading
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
        child:
            adminInventory.isCabinetsLoading &&
                !adminInventory.hasLoadedCabinets
            ? const AppLoading(message: 'Đang tải danh sách tủ...')
            : adminInventory.error != null && adminInventory.cabinets.isEmpty
            ? AppErrorView(message: adminInventory.error!, onRetry: _load)
            : adminInventory.cabinets.isEmpty
            ? const AppEmptyView(
                icon: Icons.kitchen_outlined,
                title: 'Chưa có tủ',
                message: 'Chưa có tủ để quản lý bổ sung hàng.',
              )
            : RefreshIndicator(
                onRefresh: () => _load(refresh: true),
                child: ListView.separated(
                  padding: const EdgeInsets.all(24),
                  itemBuilder: (context, index) {
                    final cabinet = adminInventory.cabinets[index];
                    return _CabinetCard(
                      cabinet: cabinet,
                      statusColor: _statusColor(cabinet.status),
                      onTap: () =>
                          context.push('/admin/cabinets/${cabinet.id}'),
                    );
                  },
                  separatorBuilder: (_, __) => const SizedBox(height: 12),
                  itemCount: adminInventory.cabinets.length,
                ),
              ),
      ),
    );
  }
}

class _CabinetCard extends StatelessWidget {
  const _CabinetCard({
    required this.cabinet,
    required this.statusColor,
    required this.onTap,
  });

  final AdminCabinetModel cabinet;
  final Color statusColor;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      cabinet.name,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 6,
                    ),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.12),
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Text(
                      AppVi.status(cabinet.status),
                      style: theme.textTheme.labelLarge?.copyWith(
                        color: statusColor,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Text(
                cabinet.cabinetCode,
                style: theme.textTheme.bodyLarge?.copyWith(
                  fontWeight: FontWeight.w600,
                ),
              ),
              if (cabinet.deviceCode != null) ...[
                const SizedBox(height: 4),
                Text(
                  'Thiết bị: ${cabinet.deviceCode}',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
              const SizedBox(height: 16),
              Row(
                children: [
                  Icon(
                    Icons.inventory_2_outlined,
                    size: 18,
                    color: theme.colorScheme.primary,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Xem tồn kho và quản lý bổ sung hàng',
                      style: theme.textTheme.bodyMedium,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const SizedBox(width: 4),
                  const Icon(Icons.chevron_right),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
