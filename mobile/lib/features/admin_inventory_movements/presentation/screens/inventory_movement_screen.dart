import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_inventory_movements/data/models/inventory_movement_model.dart';
import 'package:smart_vending_app/features/admin_inventory_movements/presentation/providers/inventory_movement_provider.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/admin_cabinet_model.dart';
import 'package:smart_vending_app/shared/presentation/product_visuals.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class InventoryMovementScreen extends ConsumerStatefulWidget {
  const InventoryMovementScreen({super.key, this.initialCabinetId});

  final String? initialCabinetId;

  @override
  ConsumerState<InventoryMovementScreen> createState() =>
      _InventoryMovementScreenState();
}

class _InventoryMovementScreenState
    extends ConsumerState<InventoryMovementScreen> {
  static const _allCabinets = '__all_cabinets__';
  final _searchController = TextEditingController();
  late final DateFormat _dateTimeFormat;
  late final DateFormat _dateFormat;

  @override
  void initState() {
    super.initState();
    _dateTimeFormat = AppVi.dateFormat('dd/MM/yyyy HH:mm');
    _dateFormat = AppVi.dateFormat('dd/MM/yyyy');
    Future.microtask(_initialize);
  }

  Future<void> _initialize() async {
    final inventory = ref.read(adminInventoryProvider);
    if (!inventory.hasLoadedCabinets) {
      await inventory.loadCabinets();
    }
    if (!mounted) return;
    await ref
        .read(inventoryMovementProvider)
        .initialize(cabinetId: widget.initialCabinetId);
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _pickDateRange() async {
    final provider = ref.read(inventoryMovementProvider);
    final now = DateTime.now();
    final selected = await showDateRangePicker(
      context: context,
      firstDate: DateTime(now.year - 5),
      lastDate: DateTime(now.year + 1),
      initialDateRange: provider.dateRange,
      helpText: 'Lọc ngày biến động kho',
    );
    if (selected != null) {
      await provider.applyDateRange(selected);
    }
  }

  String _cabinetLabel(String? cabinetId, List<AdminCabinetModel> cabinets) {
    if (cabinetId == null) return 'Tất cả tủ';
    for (final cabinet in cabinets) {
      if (cabinet.id == cabinetId) return cabinet.cabinetCode;
    }
    return 'Tủ đã chọn';
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final provider = ref.watch(inventoryMovementProvider);
    final cabinets = ref.watch(adminInventoryProvider).cabinets;

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Biến động kho')),
        body: const AppEmptyView(
          icon: Icons.admin_panel_settings_outlined,
          title: 'Chỉ dành cho quản trị viên',
          message: 'Khu vực này chỉ dành cho tài khoản quản trị.',
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: const Text('Biến động kho'),
        actions: [
          IconButton(
            tooltip: 'Tải lại biến động kho',
            onPressed: provider.isLoading
                ? null
                : () => provider.loadMovements(reset: true),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            _FilterPanel(
              searchController: _searchController,
              cabinetLabel: _cabinetLabel(provider.cabinetId, cabinets),
              cabinets: cabinets,
              selectedCabinetId: provider.cabinetId,
              selectedMovementType: provider.movementType,
              dateLabel: provider.dateRange == null
                  ? 'Tất cả ngày'
                  : '${_dateFormat.format(provider.dateRange!.start)} – ${_dateFormat.format(provider.dateRange!.end)}',
              onSearch: provider.applySearch,
              onCabinetSelected: (value) =>
                  provider.applyCabinet(value == _allCabinets ? null : value),
              onMovementTypeSelected: provider.applyMovementType,
              onPickDate: _pickDateRange,
              onClearDate: provider.dateRange == null
                  ? null
                  : () => provider.applyDateRange(null),
            ),
            if (provider.hasLoaded)
              _MovementSummary(
                total: provider.total,
                quantityIn: provider.totalQuantityIn,
                quantityOut: provider.totalQuantityOut,
              ),
            if (provider.error != null && provider.items.isNotEmpty)
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
                child: AppInlineMessage(message: provider.error!),
              ),
            const SizedBox(height: 8),
            Expanded(child: _buildBody(provider)),
          ],
        ),
      ),
    );
  }

  Widget _buildBody(InventoryMovementProvider provider) {
    if (provider.isLoading && provider.items.isEmpty) {
      return const AppLoading(message: 'Đang tải biến động kho...');
    }
    if (provider.error != null && provider.items.isEmpty) {
      return AppErrorView(
        message: provider.error!,
        onRetry: () => provider.loadMovements(reset: true),
      );
    }
    if (provider.items.isEmpty) {
      return const AppEmptyView(
        icon: Icons.swap_vert_circle_outlined,
        title: 'Không tìm thấy biến động kho',
        message: 'Không có biến động kho phù hợp bộ lọc đã chọn.',
      );
    }

    return RefreshIndicator(
      onRefresh: () => provider.loadMovements(reset: true),
      child: ListView.separated(
        padding: const EdgeInsets.fromLTRB(20, 4, 20, 32),
        itemCount: provider.items.length + (provider.canLoadMore ? 1 : 0),
        separatorBuilder: (_, __) => const SizedBox(height: 12),
        itemBuilder: (context, index) {
          if (index == provider.items.length) {
            return Padding(
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: OutlinedButton.icon(
                onPressed: provider.isLoadingMore
                    ? null
                    : () => provider.loadMovements(),
                icon: provider.isLoadingMore
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.expand_more),
                label: Text(
                  provider.isLoadingMore ? 'Đang tải...' : 'Xem thêm',
                ),
              ),
            );
          }
          return _MovementCard(
            movement: provider.items[index],
            dateLabel: _dateTimeFormat.format(
              provider.items[index].createdAt.toLocal(),
            ),
          );
        },
      ),
    );
  }
}

class _FilterPanel extends StatelessWidget {
  const _FilterPanel({
    required this.searchController,
    required this.cabinetLabel,
    required this.cabinets,
    required this.selectedCabinetId,
    required this.selectedMovementType,
    required this.dateLabel,
    required this.onSearch,
    required this.onCabinetSelected,
    required this.onMovementTypeSelected,
    required this.onPickDate,
    this.onClearDate,
  });

  final TextEditingController searchController;
  final String cabinetLabel;
  final List<AdminCabinetModel> cabinets;
  final String? selectedCabinetId;
  final String? selectedMovementType;
  final String dateLabel;
  final ValueChanged<String> onSearch;
  final ValueChanged<String> onCabinetSelected;
  final ValueChanged<String?> onMovementTypeSelected;
  final VoidCallback onPickDate;
  final VoidCallback? onClearDate;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SearchBar(
            controller: searchController,
            hintText: 'Tìm sản phẩm, SKU, tủ hoặc mã tham chiếu',
            leading: const Icon(Icons.search),
            trailing: [
              IconButton(
                tooltip: 'Xóa tìm kiếm',
                onPressed: () {
                  searchController.clear();
                  onSearch('');
                },
                icon: const Icon(Icons.close),
              ),
            ],
            onSubmitted: onSearch,
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: PopupMenuButton<String>(
                  initialValue:
                      selectedCabinetId ??
                      _InventoryMovementScreenState._allCabinets,
                  onSelected: onCabinetSelected,
                  itemBuilder: (_) => [
                    const PopupMenuItem(
                      value: _InventoryMovementScreenState._allCabinets,
                      child: Text('Tất cả tủ'),
                    ),
                    ...cabinets.map(
                      (cabinet) => PopupMenuItem(
                        value: cabinet.id,
                        child: Text('${cabinet.cabinetCode} — ${cabinet.name}'),
                      ),
                    ),
                  ],
                  child: _FilterButton(
                    icon: Icons.kitchen_outlined,
                    label: cabinetLabel,
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _FilterButton(
                  icon: Icons.date_range_outlined,
                  label: dateLabel,
                  onTap: onPickDate,
                  onClear: onClearDate,
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                _TypeChip(
                  label: 'Tất cả',
                  selected: selectedMovementType == null,
                  onSelected: () => onMovementTypeSelected(null),
                ),
                _TypeChip(
                  label: 'Bổ sung hàng',
                  selected: selectedMovementType == 'refill',
                  onSelected: () => onMovementTypeSelected('refill'),
                ),
                _TypeChip(
                  label: 'Bán hàng',
                  selected: selectedMovementType == 'sale',
                  onSelected: () => onMovementTypeSelected('sale'),
                ),
                _TypeChip(
                  label: 'Tồn đầu kỳ',
                  selected: selectedMovementType == 'opening_balance',
                  onSelected: () => onMovementTypeSelected('opening_balance'),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _FilterButton extends StatelessWidget {
  const _FilterButton({
    required this.icon,
    required this.label,
    this.onTap,
    this.onClear,
  });

  final IconData icon;
  final String label;
  final VoidCallback? onTap;
  final VoidCallback? onClear;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Theme.of(context).colorScheme.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(12),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(12),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
          child: Row(
            children: [
              Icon(icon, size: 18),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(context).textTheme.labelLarge,
                ),
              ),
              if (onClear != null)
                GestureDetector(
                  onTap: onClear,
                  child: const Icon(Icons.close, size: 17),
                )
              else
                const Icon(Icons.arrow_drop_down, size: 20),
            ],
          ),
        ),
      ),
    );
  }
}

class _TypeChip extends StatelessWidget {
  const _TypeChip({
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

class _MovementSummary extends StatelessWidget {
  const _MovementSummary({
    required this.total,
    required this.quantityIn,
    required this.quantityOut,
  });

  final int total;
  final int quantityIn;
  final int quantityOut;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 4),
      child: Row(
        children: [
          Expanded(
            child: _SummaryItem(
              label: 'Bản ghi',
              value: '$total',
              color: Theme.of(context).colorScheme.primary,
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: _SummaryItem(
              label: 'Nhập kho',
              value: '+$quantityIn',
              color: Colors.green,
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: _SummaryItem(
              label: 'Xuất kho',
              value: '-$quantityOut',
              color: Colors.red,
            ),
          ),
        ],
      ),
    );
  }
}

class _SummaryItem extends StatelessWidget {
  const _SummaryItem({
    required this.label,
    required this.value,
    required this.color,
  });

  final String label;
  final String value;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 12),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 3),
          Text(
            value,
            style: Theme.of(context).textTheme.titleMedium?.copyWith(
              color: color,
              fontWeight: FontWeight.w800,
            ),
          ),
        ],
      ),
    );
  }
}

class _MovementCard extends StatelessWidget {
  const _MovementCard({required this.movement, required this.dateLabel});

  final InventoryMovementModel movement;
  final String dateLabel;

  String get _typeLabel => switch (movement.movementType) {
    'refill' => 'Bổ sung hàng',
    'sale' => 'Bán hàng',
    'opening_balance' => 'Tồn đầu kỳ',
    _ => AppVi.status(movement.movementType),
  };

  IconData get _icon => switch (movement.movementType) {
    'refill' => Icons.add_box_outlined,
    'sale' => Icons.shopping_bag_outlined,
    'opening_balance' => Icons.inventory_2_outlined,
    _ => Icons.swap_vert,
  };

  @override
  Widget build(BuildContext context) {
    final positive = movement.quantityDelta >= 0;
    final color = positive ? Colors.green : Colors.red;
    final unitLabel = movement.productUnit.toLowerCase() == 'box'
        ? ProductVisuals.unitLabel
        : AppVi.unit(movement.productUnit);
    final delta = positive
        ? '+${movement.quantityDelta}'
        : '${movement.quantityDelta}';

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Icon(_icon, color: color),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        movement.productName,
                        style: Theme.of(context).textTheme.titleMedium
                            ?.copyWith(fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '${movement.productSku} • ${movement.cabinetCode}',
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: Theme.of(context).colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ],
                  ),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      delta,
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        color: color,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    Text(
                      unitLabel,
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 14),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _InfoChip(icon: Icons.sync_alt, label: _typeLabel),
                _InfoChip(
                  icon: Icons.inventory_outlined,
                  label:
                      '${movement.quantityBefore} → ${movement.quantityAfter}',
                ),
                _InfoChip(icon: Icons.schedule, label: dateLabel),
              ],
            ),
            if (movement.actorUserName != null ||
                movement.referenceCode != null ||
                movement.reason != null) ...[
              const Divider(height: 24),
              if (movement.actorUserName != null)
                _DetailLine(
                  icon: Icons.person_outline,
                  text: movement.actorUserName!,
                ),
              if (movement.referenceCode != null)
                _DetailLine(icon: Icons.tag, text: movement.referenceCode!),
              if (movement.reason != null && movement.reason!.isNotEmpty)
                _DetailLine(icon: Icons.notes, text: movement.reason!),
            ],
          ],
        ),
      ),
    );
  }
}

class _InfoChip extends StatelessWidget {
  const _InfoChip({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14),
          const SizedBox(width: 5),
          Text(label, style: Theme.of(context).textTheme.bodySmall),
        ],
      ),
    );
  }
}

class _DetailLine extends StatelessWidget {
  const _DetailLine({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 5),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            icon,
            size: 16,
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
          const SizedBox(width: 7),
          Expanded(
            child: Text(text, style: Theme.of(context).textTheme.bodySmall),
          ),
        ],
      ),
    );
  }
}
