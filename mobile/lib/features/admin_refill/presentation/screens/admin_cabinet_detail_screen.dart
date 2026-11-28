import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/cabinet_inventory_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class AdminCabinetDetailScreen extends ConsumerStatefulWidget {
  const AdminCabinetDetailScreen({super.key, required this.cabinetId});

  final String cabinetId;

  @override
  ConsumerState<AdminCabinetDetailScreen> createState() =>
      _AdminCabinetDetailScreenState();
}

class _AdminCabinetDetailScreenState
    extends ConsumerState<AdminCabinetDetailScreen> {
  late final NumberFormat _currencyFormat;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,##0', 'vi_VN');
    Future.microtask(_load);
  }

  Future<void> _load({bool refresh = false}) async {
    final provider = ref.read(adminInventoryProvider);
    if (refresh) {
      await provider.loadCabinetInventory(widget.cabinetId, silent: true);
      return;
    }
    await provider.loadCabinetInventory(widget.cabinetId);
  }

  String _formatMoney(double amount) => '${_currencyFormat.format(amount)} đ';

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
    final inventory =
        adminInventory.selectedInventory?.cabinetId == widget.cabinetId
        ? adminInventory.selectedInventory
        : null;

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Chi tiết tủ')),
        body: const AppEmptyView(
          icon: Icons.admin_panel_settings_outlined,
          title: 'Chỉ dành cho quản trị viên',
          message: 'Khu vực này chỉ dành cho tài khoản quản trị.',
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: const Text('Chi tiết tủ'),
        actions: [
          IconButton(
            onPressed: adminInventory.isInventoryLoading
                ? null
                : () => _load(refresh: true),
            tooltip: 'Tải lại tồn kho',
            icon: adminInventory.isInventoryLoading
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
            adminInventory.isInventoryLoading &&
                !adminInventory.hasLoadedInventory
            ? const AppLoading(message: 'Đang tải tồn kho của tủ...')
            : adminInventory.error != null && inventory == null
            ? AppErrorView(message: adminInventory.error!, onRetry: _load)
            : inventory == null
            ? const AppEmptyView(
                icon: Icons.inventory_2_outlined,
                message: 'Chưa có dữ liệu tồn kho của tủ.',
              )
            : RefreshIndicator(
                onRefresh: () => _load(refresh: true),
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    _SummaryCard(
                      inventory: inventory,
                      statusColor: _statusColor(inventory.cabinetStatus),
                    ),
                    if (inventory.hasActiveSession) ...[
                      const SizedBox(height: 16),
                      const AppInlineMessage(
                        message:
                            'Tủ đang có phiên mua sắm. Tạm thời không thể bổ sung hàng.',
                      ),
                    ],
                    if (adminInventory.successMessage != null) ...[
                      const SizedBox(height: 16),
                      AppInlineMessage(
                        message: adminInventory.successMessage!,
                        tone: AppInlineMessageTone.success,
                      ),
                    ],
                    if (adminInventory.error != null &&
                        inventory.items.isNotEmpty) ...[
                      const SizedBox(height: 16),
                      AppInlineMessage(message: adminInventory.error!),
                    ],
                    const SizedBox(height: 24),
                    Row(
                      children: [
                        Expanded(
                          child: ElevatedButton.icon(
                            onPressed: inventory.hasActiveSession
                                ? null
                                : () => context.push(
                                    '/admin/cabinets/${widget.cabinetId}/refill',
                                  ),
                            icon: const Icon(Icons.add_box_outlined),
                            label: const Text('Bổ sung hàng vào tủ'),
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: () => context.push(
                              '/admin/cabinets/${widget.cabinetId}/refill-logs',
                            ),
                            icon: const Icon(Icons.history),
                            label: const Text('Xem lịch sử'),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 12),
                    SizedBox(
                      width: double.infinity,
                      child: OutlinedButton.icon(
                        onPressed: () => context.push(
                          '/admin/inventory-movements?cabinetId=${widget.cabinetId}',
                        ),
                        icon: const Icon(Icons.swap_vert_circle_outlined),
                        label: const Text('Xem biến động kho'),
                      ),
                    ),
                    const SizedBox(height: 24),
                    Text(
                      'Tồn kho',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 12),
                    if (inventory.items.isEmpty)
                      const AppEmptyView(
                        icon: Icons.inbox_outlined,
                        title: 'Chưa có sản phẩm trong kho',
                        message:
                            'Tủ chưa có hàng. Hãy bổ sung sản phẩm đầu tiên.',
                      )
                    else
                      ...inventory.items.map(
                        (item) => Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: _InventoryCard(
                            item: item,
                            priceLabel: _formatMoney(item.unitPrice),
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

class _SummaryCard extends StatelessWidget {
  const _SummaryCard({required this.inventory, required this.statusColor});

  final CabinetInventoryModel inventory;
  final Color statusColor;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    inventory.cabinetName,
                    style: theme.textTheme.headlineSmall?.copyWith(
                      fontWeight: FontWeight.bold,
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
                    AppVi.status(inventory.cabinetStatus),
                    style: theme.textTheme.labelLarge?.copyWith(
                      color: statusColor,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              inventory.cabinetCode,
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 16),
            Wrap(
              spacing: 12,
              runSpacing: 12,
              children: [
                _MetaChip(
                  label: 'Sản phẩm trong kho',
                  value: '${inventory.items.length}',
                ),
                _MetaChip(
                  label: 'Trạng thái phiên',
                  value: inventory.hasActiveSession
                      ? 'Đang sử dụng'
                      : 'Sẵn sàng',
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _MetaChip extends StatelessWidget {
  const _MetaChip({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(14),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 4),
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

class _InventoryCard extends StatelessWidget {
  const _InventoryCard({required this.item, required this.priceLabel});

  final CabinetInventoryItemModel item;
  final String priceLabel;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              item.productName,
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              item.sku,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: _InventoryMetric(
                    label: 'Số lượng',
                    value: '${item.quantity}',
                  ),
                ),
                Expanded(
                  child: _InventoryMetric(label: 'Đơn giá', value: priceLabel),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _InventoryMetric extends StatelessWidget {
  const _InventoryMetric({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: theme.textTheme.bodySmall?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
        const SizedBox(height: 4),
        Text(
          value,
          style: theme.textTheme.titleSmall?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
      ],
    );
  }
}
