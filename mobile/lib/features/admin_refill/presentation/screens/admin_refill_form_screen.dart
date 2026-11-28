import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/cabinet_inventory_model.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class AdminRefillFormScreen extends ConsumerStatefulWidget {
  const AdminRefillFormScreen({super.key, required this.cabinetId});

  final String cabinetId;

  @override
  ConsumerState<AdminRefillFormScreen> createState() =>
      _AdminRefillFormScreenState();
}

class _AdminRefillFormScreenState extends ConsumerState<AdminRefillFormScreen> {
  final _formKey = GlobalKey<FormState>();
  final _noteController = TextEditingController();
  final List<_RefillDraftLine> _lines = [];
  late final NumberFormat _currencyFormat;

  bool _initializedLines = false;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,##0', 'vi_VN');
    Future.microtask(_load);
  }

  @override
  void dispose() {
    _noteController.dispose();
    for (final line in _lines) {
      line.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    final provider = ref.read(adminInventoryProvider);
    final inventory = provider.selectedInventory;

    if (inventory == null || inventory.cabinetId != widget.cabinetId) {
      await provider.loadCabinetInventory(widget.cabinetId);
    }

    _initializeLines(ref.read(adminInventoryProvider).selectedInventory);
  }

  void _initializeLines(CabinetInventoryModel? inventory) {
    if (_initializedLines || inventory == null) {
      return;
    }

    for (final item in inventory.items) {
      _lines.add(_RefillDraftLine.fromInventory(item));
    }

    if (_lines.isEmpty) {
      _lines.add(_RefillDraftLine.blank());
    }

    _initializedLines = true;
    if (mounted) {
      setState(() {});
    }
  }

  void _addBlankLine() {
    setState(() {
      _lines.add(_RefillDraftLine.blank());
    });
  }

  void _removeLine(_RefillDraftLine line) {
    setState(() {
      line.dispose();
      _lines.remove(line);
      if (_lines.isEmpty) {
        _lines.add(_RefillDraftLine.blank());
      }
    });
  }

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate()) {
      return;
    }

    final items = <Map<String, dynamic>>[];
    for (final line in _lines) {
      final parsed = line.toPayload();
      if (parsed != null) {
        items.add(parsed);
      }
    }

    if (items.isEmpty) {
      ref.read(adminInventoryProvider).clearMessages();
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Nhập số lượng bổ sung lớn hơn 0 cho ít nhất một sản phẩm.',
          ),
        ),
      );
      return;
    }

    final result = await ref
        .read(adminInventoryProvider)
        .submitRefill(
          cabinetId: widget.cabinetId,
          items: items,
          note: _noteController.text,
        );

    if (result == null || !mounted) {
      return;
    }

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          AppVi.errorMessage(
            result.message,
            fallback: 'Đã bổ sung hàng thành công.',
          ),
        ),
      ),
    );
    context.pop();
  }

  String _formatMoney(double amount) => '${_currencyFormat.format(amount)} đ';

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final provider = ref.watch(adminInventoryProvider);
    final inventory = provider.selectedInventory?.cabinetId == widget.cabinetId
        ? provider.selectedInventory
        : null;

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Bổ sung hàng vào tủ')),
        body: const Center(child: Text('Cần quyền quản trị viên.')),
      );
    }

    if (provider.isInventoryLoading && inventory == null) {
      return const Scaffold(
        body: SafeArea(
          child: AppLoading(message: 'Đang tải biểu mẫu bổ sung hàng...'),
        ),
      );
    }

    if (inventory == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Bổ sung hàng vào tủ')),
        body: Center(
          child: Text(provider.error ?? 'Chưa có thông tin tồn kho của tủ.'),
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(title: Text('Bổ sung hàng cho ${inventory.cabinetCode}')),
      body: SafeArea(
        child: Form(
          key: _formKey,
          child: ListView(
            padding: const EdgeInsets.all(24),
            children: [
              Text(
                inventory.cabinetName,
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'Thêm số lượng cho sản phẩm hiện có hoặc nhập SKU từ danh mục. Tên, giá và khối lượng được quản lý tại mục Quản lý sản phẩm.',
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
              if (inventory.hasActiveSession) ...[
                const SizedBox(height: 16),
                const AppInlineMessage(
                  message:
                      'Không thể bổ sung hàng khi tủ đang có phiên mua sắm.',
                ),
              ],
              if (provider.error != null) ...[
                const SizedBox(height: 16),
                AppInlineMessage(message: provider.error!),
              ],
              const SizedBox(height: 24),
              ..._lines.map(
                (line) => Padding(
                  padding: const EdgeInsets.only(bottom: 16),
                  child: _RefillLineCard(
                    line: line,
                    priceLabelBuilder: _formatMoney,
                    onRemove: _lines.length > 1
                        ? () => _removeLine(line)
                        : null,
                  ),
                ),
              ),
              TextButton.icon(
                onPressed: _addBlankLine,
                icon: const Icon(Icons.add),
                label: const Text('Thêm sản phẩm khác'),
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _noteController,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Ghi chú quản trị',
                  hintText: 'Ghi chú cho lần bổ sung hàng (không bắt buộc)',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 24),
              SizedBox(
                height: 52,
                child: ElevatedButton.icon(
                  onPressed: provider.isSubmitting || inventory.hasActiveSession
                      ? null
                      : _submit,
                  icon: provider.isSubmitting
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: Colors.white,
                          ),
                        )
                      : const Icon(Icons.save_outlined),
                  label: Text(
                    provider.isSubmitting
                        ? 'Đang gửi...'
                        : 'Xác nhận bổ sung hàng',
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

class _RefillLineCard extends StatelessWidget {
  const _RefillLineCard({
    required this.line,
    required this.priceLabelBuilder,
    this.onRemove,
  });

  final _RefillDraftLine line;
  final String Function(double) priceLabelBuilder;
  final VoidCallback? onRemove;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    line.isExistingItem
                        ? 'Sản phẩm đã có trong kho'
                        : 'Sản phẩm mới trong kho',
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                if (onRemove != null)
                  IconButton(
                    onPressed: onRemove,
                    tooltip: 'Xóa sản phẩm',
                    icon: const Icon(Icons.delete_outline),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            TextFormField(
              controller: line.skuController,
              readOnly: line.isExistingItem,
              decoration: const InputDecoration(
                labelText: 'SKU',
                border: OutlineInputBorder(),
              ),
              validator: (value) {
                if (line.shouldSubmit &&
                    (value == null || value.trim().isEmpty)) {
                  return 'Vui lòng nhập SKU.';
                }
                return null;
              },
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: line.productNameController,
              readOnly: line.isExistingItem,
              decoration: const InputDecoration(
                labelText: 'Tên sản phẩm',
                border: OutlineInputBorder(),
              ),
              validator: (value) {
                if (line.shouldSubmit &&
                    (value == null || value.trim().isEmpty)) {
                  return 'Vui lòng nhập tên sản phẩm.';
                }
                return null;
              },
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: TextFormField(
                    controller: line.unitPriceController,
                    keyboardType: const TextInputType.numberWithOptions(
                      decimal: true,
                    ),
                    readOnly: line.isExistingItem,
                    decoration: const InputDecoration(
                      labelText: 'Đơn giá',
                      border: OutlineInputBorder(),
                    ),
                    validator: (value) {
                      if (!line.shouldSubmit) {
                        return null;
                      }
                      final parsed = double.tryParse(value?.trim() ?? '');
                      if (parsed == null || parsed < 0) {
                        return 'Vui lòng nhập giá hợp lệ.';
                      }
                      return null;
                    },
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: TextFormField(
                    controller: line.unitWeightController,
                    keyboardType: const TextInputType.numberWithOptions(
                      decimal: true,
                    ),
                    readOnly: line.isExistingItem,
                    decoration: const InputDecoration(
                      labelText: 'Khối lượng / hộp (g)',
                      border: OutlineInputBorder(),
                    ),
                    validator: (value) {
                      if (!line.shouldSubmit) {
                        return null;
                      }
                      final parsed = double.tryParse(value?.trim() ?? '');
                      if (parsed == null || parsed < 0) {
                        return 'Vui lòng nhập khối lượng hợp lệ.';
                      }
                      return null;
                    },
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: line.quantityController,
              keyboardType: TextInputType.number,
              decoration: InputDecoration(
                labelText: line.isExistingItem
                    ? 'Số lượng cần thêm (hộp)'
                    : 'Số lượng bổ sung (hộp)',
                border: const OutlineInputBorder(),
              ),
              validator: (value) {
                if (!line.shouldSubmit) {
                  return null;
                }
                final parsed = int.tryParse(value?.trim() ?? '');
                if (parsed == null || parsed <= 0) {
                  return 'Vui lòng nhập số lượng lớn hơn 0.';
                }
                return null;
              },
            ),
            if (line.isExistingItem && line.currentQuantity != null) ...[
              const SizedBox(height: 12),
              Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  'Hiện có: ${line.currentQuantity} hộp • ${priceLabelBuilder(line.currentUnitPrice ?? 0)} • ${(line.currentUnitWeightGrams ?? 0).toStringAsFixed(0)} g/hộp',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _RefillDraftLine {
  _RefillDraftLine({
    required this.skuController,
    required this.productNameController,
    required this.unitPriceController,
    required this.unitWeightController,
    required this.quantityController,
    required this.isExistingItem,
    this.currentQuantity,
    this.currentUnitPrice,
    this.currentUnitWeightGrams,
  });

  factory _RefillDraftLine.fromInventory(CabinetInventoryItemModel item) {
    return _RefillDraftLine(
      skuController: TextEditingController(text: item.sku),
      productNameController: TextEditingController(text: item.productName),
      unitPriceController: TextEditingController(
        text: item.unitPrice.toStringAsFixed(2),
      ),
      unitWeightController: TextEditingController(
        text: item.unitWeightGrams.toStringAsFixed(1),
      ),
      quantityController: TextEditingController(),
      isExistingItem: true,
      currentQuantity: item.quantity,
      currentUnitPrice: item.unitPrice,
      currentUnitWeightGrams: item.unitWeightGrams,
    );
  }

  factory _RefillDraftLine.blank() {
    return _RefillDraftLine(
      skuController: TextEditingController(),
      productNameController: TextEditingController(),
      unitPriceController: TextEditingController(),
      unitWeightController: TextEditingController(),
      quantityController: TextEditingController(),
      isExistingItem: false,
    );
  }

  final TextEditingController skuController;
  final TextEditingController productNameController;
  final TextEditingController unitPriceController;
  final TextEditingController unitWeightController;
  final TextEditingController quantityController;
  final bool isExistingItem;
  final int? currentQuantity;
  final double? currentUnitPrice;
  final double? currentUnitWeightGrams;

  bool get shouldSubmit {
    if (isExistingItem) {
      return quantityController.text.trim().isNotEmpty;
    }

    final sku = skuController.text.trim();
    final productName = productNameController.text.trim();
    final unitPrice = unitPriceController.text.trim();
    final unitWeight = unitWeightController.text.trim();
    final quantity = quantityController.text.trim();

    return sku.isNotEmpty ||
        productName.isNotEmpty ||
        unitPrice.isNotEmpty ||
        unitWeight.isNotEmpty ||
        quantity.isNotEmpty;
  }

  Map<String, dynamic>? toPayload() {
    final quantity = int.tryParse(quantityController.text.trim());
    if (quantity == null || quantity <= 0) {
      return null;
    }

    final sku = skuController.text.trim();
    final productName = productNameController.text.trim();
    final unitPrice = double.tryParse(unitPriceController.text.trim());
    final unitWeight = double.tryParse(unitWeightController.text.trim());
    if (sku.isEmpty ||
        productName.isEmpty ||
        unitPrice == null ||
        unitWeight == null) {
      return null;
    }

    return {
      'sku': sku,
      'product_name': productName,
      'unit_price': unitPrice.toStringAsFixed(2),
      'unit_weight_grams': unitWeight,
      'quantity_added': quantity,
    };
  }

  void dispose() {
    skuController.dispose();
    productNameController.dispose();
    unitPriceController.dispose();
    unitWeightController.dispose();
    quantityController.dispose();
  }
}
