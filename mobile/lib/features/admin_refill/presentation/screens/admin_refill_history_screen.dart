import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/cabinet_refill_log_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class AdminRefillHistoryScreen extends ConsumerStatefulWidget {
  const AdminRefillHistoryScreen({super.key, required this.cabinetId});

  final String cabinetId;

  @override
  ConsumerState<AdminRefillHistoryScreen> createState() =>
      _AdminRefillHistoryScreenState();
}

class _AdminRefillHistoryScreenState
    extends ConsumerState<AdminRefillHistoryScreen> {
  late final NumberFormat _currencyFormat;
  late final DateFormat _dateFormat;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,##0', 'vi_VN');
    _dateFormat = AppVi.dateFormat('dd/MM/yyyy HH:mm');
    Future.microtask(_load);
  }

  Future<void> _load({bool refresh = false}) async {
    await ref
        .read(adminInventoryProvider)
        .loadRefillLogs(widget.cabinetId, silent: refresh);
  }

  String _formatMoney(double amount) => '${_currencyFormat.format(amount)} đ';

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final provider = ref.watch(adminInventoryProvider);
    final inventory = provider.selectedInventory?.cabinetId == widget.cabinetId
        ? provider.selectedInventory
        : null;
    final refillLogs = provider.refillLogsCabinetId == widget.cabinetId
        ? provider.refillLogs
        : const <CabinetRefillLogModel>[];

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Lịch sử bổ sung hàng')),
        body: const AppEmptyView(
          icon: Icons.admin_panel_settings_outlined,
          title: 'Chỉ dành cho quản trị viên',
          message: 'Khu vực này chỉ dành cho tài khoản quản trị.',
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: Text(
          inventory != null
              ? 'Lịch sử bổ sung hàng • ${inventory.cabinetCode}'
              : 'Lịch sử bổ sung hàng',
        ),
        actions: [
          IconButton(
            onPressed: provider.isLogsLoading
                ? null
                : () => _load(refresh: true),
            tooltip: 'Tải lại lịch sử bổ sung hàng',
            icon: provider.isLogsLoading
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
        child: provider.isLogsLoading && !provider.hasLoadedLogs
            ? const AppLoading(message: 'Đang tải lịch sử bổ sung hàng...')
            : provider.error != null && refillLogs.isEmpty
            ? AppErrorView(message: provider.error!, onRetry: _load)
            : refillLogs.isEmpty
            ? const AppEmptyView(
                icon: Icons.history_toggle_off_outlined,
                title: 'Chưa có lịch sử bổ sung hàng',
                message:
                    'Tủ chưa được bổ sung hàng. Các lần bổ sung hoàn tất sẽ hiển thị tại đây.',
              )
            : RefreshIndicator(
                onRefresh: () => _load(refresh: true),
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    if (provider.error != null) ...[
                      AppInlineMessage(message: provider.error!),
                      const SizedBox(height: 16),
                    ],
                    ...refillLogs.map(
                      (log) => Padding(
                        padding: const EdgeInsets.only(bottom: 12),
                        child: _RefillLogCard(
                          log: log,
                          dateLabel: _dateFormat.format(
                            log.createdAt.toLocal(),
                          ),
                          priceLabelBuilder: _formatMoney,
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

class _RefillLogCard extends StatelessWidget {
  const _RefillLogCard({
    required this.log,
    required this.dateLabel,
    required this.priceLabelBuilder,
  });

  final CabinetRefillLogModel log;
  final String dateLabel;
  final String Function(double) priceLabelBuilder;

  int get totalUnitsAdded =>
      log.items.fold<int>(0, (total, item) => total + item.quantityAdded);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: ExpansionTile(
        tilePadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        title: Text(
          log.adminUserName ?? 'Quản trị viên ${log.adminUserId}',
          style: theme.textTheme.titleMedium?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const SizedBox(height: 4),
            Text(dateLabel),
            const SizedBox(height: 4),
            Text(
              'Đã thêm $totalUnitsAdded sản phẩm',
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            if (log.note?.trim().isNotEmpty ?? false) ...[
              const SizedBox(height: 4),
              Text(
                log.note!,
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
            ],
          ],
        ),
        children: [
          for (final item in log.items) ...[
            _RefillLogItemRow(
              item: item,
              priceLabel: priceLabelBuilder(item.unitPrice),
            ),
            if (item != log.items.last) const Divider(height: 20),
          ],
        ],
      ),
    );
  }
}

class _RefillLogItemRow extends StatelessWidget {
  const _RefillLogItemRow({required this.item, required this.priceLabel});

  final CabinetRefillLogItemModel item;
  final String priceLabel;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.inventory_2_outlined, size: 18),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                item.productName,
                style: theme.textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                '${item.sku} • +${item.quantityAdded} • $priceLabel',
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
