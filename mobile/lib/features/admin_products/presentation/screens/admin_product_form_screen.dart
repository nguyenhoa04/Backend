import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_products/data/models/admin_product_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class AdminProductFormScreen extends ConsumerStatefulWidget {
  const AdminProductFormScreen({super.key, this.productId});

  final String? productId;

  bool get isEditing => productId != null;

  @override
  ConsumerState<AdminProductFormScreen> createState() =>
      _AdminProductFormScreenState();
}

class _AdminProductFormScreenState
    extends ConsumerState<AdminProductFormScreen> {
  final _formKey = GlobalKey<FormState>();
  final _skuController = TextEditingController();
  final _nameController = TextEditingController();
  final _aiClassController = TextEditingController();
  final _unitController = TextEditingController(text: 'box');
  final _priceController = TextEditingController();
  final _weightController = TextEditingController();
  final _imageUrlController = TextEditingController();

  bool _isActive = true;
  bool _ready = false;
  AdminProductModel? _product;

  @override
  void initState() {
    super.initState();
    Future.microtask(_initialize);
  }

  Future<void> _initialize() async {
    if (!widget.isEditing) {
      if (mounted) setState(() => _ready = true);
      return;
    }
    final product = await ref
        .read(adminProductProvider)
        .getProduct(widget.productId!);
    if (!mounted || product == null) return;
    _product = product;
    _skuController.text = product.sku;
    _nameController.text = product.name;
    _aiClassController.text = product.aiClass ?? '';
    _unitController.text = product.unit;
    _priceController.text = product.unitPrice.toStringAsFixed(2);
    _weightController.text = product.unitWeightGrams.toStringAsFixed(1);
    _imageUrlController.text = product.imageUrl ?? '';
    setState(() {
      _isActive = product.isActive;
      _ready = true;
    });
  }

  @override
  void dispose() {
    _skuController.dispose();
    _nameController.dispose();
    _aiClassController.dispose();
    _unitController.dispose();
    _priceController.dispose();
    _weightController.dispose();
    _imageUrlController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate()) return;
    final provider = ref.read(adminProductProvider);
    provider.clearError();

    final payload = <String, dynamic>{
      'sku': _skuController.text.trim(),
      'name': _nameController.text.trim(),
      'ai_class': _emptyToNull(_aiClassController.text),
      'unit': _unitController.text.trim(),
      'unit_price': double.parse(_priceController.text.trim()),
      'unit_weight_grams': double.parse(_weightController.text.trim()),
      'image_url': _emptyToNull(_imageUrlController.text),
      'is_active': _isActive,
    };

    final saved = widget.isEditing
        ? await provider.updateProduct(widget.productId!, payload)
        : await provider.createProduct(payload);
    if (!mounted || saved == null) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          widget.isEditing
              ? 'Đã cập nhật ${saved.name}.'
              : 'Đã thêm ${saved.name} vào danh mục.',
        ),
      ),
    );
    context.pop(true);
  }

  String? _emptyToNull(String value) {
    final cleaned = value.trim();
    return cleaned.isEmpty ? null : cleaned;
  }

  String? _required(String? value, String label) {
    if (value == null || value.trim().isEmpty) return 'Vui lòng nhập $label.';
    return null;
  }

  String? _nonNegativeNumber(String? value, String label) {
    final parsed = double.tryParse(value?.trim() ?? '');
    if (parsed == null || parsed < 0) return 'Vui lòng nhập $label hợp lệ.';
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final provider = ref.watch(adminProductProvider);

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Quản lý sản phẩm')),
        body: const AppEmptyView(
          icon: Icons.admin_panel_settings_outlined,
          title: 'Chỉ dành cho quản trị viên',
          message: 'Khu vực này chỉ dành cho tài khoản quản trị.',
        ),
      );
    }

    if (!_ready) {
      if (widget.isEditing && !provider.isLoading && provider.error != null) {
        return Scaffold(
          appBar: AppBar(title: const Text('Sửa sản phẩm')),
          body: AppEmptyView(
            icon: Icons.error_outline,
            title: 'Sản phẩm không khả dụng',
            message: provider.error!,
          ),
        );
      }
      return const Scaffold(
        body: SafeArea(child: AppLoading(message: 'Đang tải sản phẩm...')),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.isEditing ? 'Sửa sản phẩm' : 'Thêm sản phẩm'),
      ),
      body: SafeArea(
        child: Form(
          key: _formKey,
          child: ListView(
            padding: const EdgeInsets.all(24),
            children: [
              Text(
                widget.isEditing
                    ? 'Cập nhật ${_product?.name ?? 'sản phẩm'}'
                    : 'Tạo sản phẩm trong danh mục',
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'Danh mục hỗ trợ nhiều sản phẩm. Đồ uống dùng đơn vị lon, sản phẩm đóng hộp dùng đơn vị hộp.',
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
              if (provider.error != null) ...[
                const SizedBox(height: 16),
                AppInlineMessage(message: provider.error!),
              ],
              const SizedBox(height: 24),
              TextFormField(
                controller: _skuController,
                textCapitalization: TextCapitalization.none,
                decoration: const InputDecoration(
                  labelText: 'SKU',
                  hintText: 'milo, th_milk, ovaltine…',
                  border: OutlineInputBorder(),
                  helperText:
                      'Mã định danh duy nhất; được lưu bằng chữ thường.',
                ),
                validator: (value) => _required(value, 'SKU'),
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _nameController,
                textCapitalization: TextCapitalization.words,
                decoration: const InputDecoration(
                  labelText: 'Tên hiển thị',
                  hintText: 'Milo',
                  border: OutlineInputBorder(),
                ),
                validator: (value) => _required(value, 'tên hiển thị'),
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _aiClassController,
                textCapitalization: TextCapitalization.none,
                decoration: const InputDecoration(
                  labelText: 'Nhãn AI (không bắt buộc)',
                  hintText: 'milo',
                  border: OutlineInputBorder(),
                  helperText: 'Nhãn duy nhất để ánh xạ mô hình AI.',
                ),
              ),
              const SizedBox(height: 16),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: TextFormField(
                      controller: _unitController,
                      decoration: const InputDecoration(
                        labelText: 'Đơn vị',
                        hintText: 'box',
                        border: OutlineInputBorder(),
                      ),
                      validator: (value) => _required(value, 'Đơn vị'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: TextFormField(
                      controller: _priceController,
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                      ),
                      inputFormatters: [
                        FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                      ],
                      decoration: const InputDecoration(
                        labelText: 'Giá (đ)',
                        border: OutlineInputBorder(),
                      ),
                      validator: (value) => _nonNegativeNumber(value, 'giá'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _weightController,
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                inputFormatters: [
                  FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                ],
                decoration: const InputDecoration(
                  labelText: 'Khối lượng mỗi sản phẩm (g)',
                  hintText: '600',
                  border: OutlineInputBorder(),
                  helperText:
                      'Dùng để tính khối lượng khi lấy hoặc trả sản phẩm.',
                ),
                validator: (value) => _nonNegativeNumber(value, 'khối lượng'),
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _imageUrlController,
                keyboardType: TextInputType.url,
                decoration: const InputDecoration(
                  labelText: 'Địa chỉ ảnh (không bắt buộc)',
                  hintText: 'https://…',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 16),
              SwitchListTile.adaptive(
                contentPadding: const EdgeInsets.symmetric(horizontal: 4),
                title: const Text('Sản phẩm đang hoạt động'),
                subtitle: Text(
                  _isActive
                      ? 'Hiển thị trong danh mục tủ của khách hàng.'
                      : 'Ẩn với khách hàng; giữ nguyên lịch sử.',
                ),
                value: _isActive,
                onChanged: (value) => setState(() => _isActive = value),
              ),
              const SizedBox(height: 24),
              SizedBox(
                height: 52,
                child: ElevatedButton.icon(
                  onPressed: provider.isSubmitting ? null : _submit,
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
                        ? 'Saving...'
                        : widget.isEditing
                        ? 'Lưu thay đổi'
                        : 'Tạo sản phẩm',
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
