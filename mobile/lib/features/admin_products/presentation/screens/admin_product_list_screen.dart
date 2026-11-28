import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_products/data/models/admin_product_model.dart';
import 'package:smart_vending_app/features/admin_products/presentation/providers/admin_product_provider.dart';
import 'package:smart_vending_app/shared/presentation/product_visuals.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_error_view.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

enum _ProductFilter { all, active, inactive }

class AdminProductListScreen extends ConsumerStatefulWidget {
  const AdminProductListScreen({super.key});

  @override
  ConsumerState<AdminProductListScreen> createState() =>
      _AdminProductListScreenState();
}

class _AdminProductListScreenState
    extends ConsumerState<AdminProductListScreen> {
  final _searchController = TextEditingController();
  late final NumberFormat _currencyFormat;

  @override
  void initState() {
    super.initState();
    _currencyFormat = NumberFormat('#,##0', 'vi_VN');
    Future.microtask(() => ref.read(adminProductProvider).loadProducts());
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _search() {
    return ref
        .read(adminProductProvider)
        .loadProducts(search: _searchController.text);
  }

  Future<void> _setFilter(_ProductFilter filter) {
    final active = switch (filter) {
      _ProductFilter.all => null,
      _ProductFilter.active => true,
      _ProductFilter.inactive => false,
    };
    return ref
        .read(adminProductProvider)
        .loadProducts(activeFilter: active, setFilter: true);
  }

  _ProductFilter _currentFilter(bool? value) {
    if (value == true) return _ProductFilter.active;
    if (value == false) return _ProductFilter.inactive;
    return _ProductFilter.all;
  }

  Future<void> _toggleActive(AdminProductModel product, bool active) async {
    final updated = await ref
        .read(adminProductProvider)
        .setProductActive(product, active);
    if (!mounted) return;
    if (updated != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            active
                ? '${updated.name} đã được hiển thị.'
                : 'Đã ẩn ${updated.name} khỏi danh mục khách hàng.',
          ),
        ),
      );
    } else {
      final error = ref.read(adminProductProvider).error;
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

    return Scaffold(
      appBar: AppBar(
        title: const Text('Quản lý sản phẩm'),
        actions: [
          IconButton(
            tooltip: 'Tải lại sản phẩm',
            onPressed: provider.isLoading ? null : _search,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => context.push('/admin/products/new'),
        icon: const Icon(Icons.add),
        label: const Text('Thêm sản phẩm'),
      ),
      body: SafeArea(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 20, 12),
              child: Row(
                children: [
                  Expanded(
                    child: SearchBar(
                      controller: _searchController,
                      hintText: 'Tìm tên, SKU hoặc nhãn AI',
                      leading: const Icon(Icons.search),
                      trailing: [
                        if (_searchController.text.isNotEmpty)
                          IconButton(
                            tooltip: 'Xóa tìm kiếm',
                            onPressed: () {
                              _searchController.clear();
                              setState(() {});
                              _search();
                            },
                            icon: const Icon(Icons.close),
                          ),
                      ],
                      onChanged: (_) => setState(() {}),
                      onSubmitted: (_) => _search(),
                    ),
                  ),
                  const SizedBox(width: 10),
                  PopupMenuButton<_ProductFilter>(
                    tooltip: 'Lọc sản phẩm',
                    initialValue: _currentFilter(provider.activeFilter),
                    onSelected: _setFilter,
                    itemBuilder: (_) => const [
                      PopupMenuItem(
                        value: _ProductFilter.all,
                        child: Text('Tất cả sản phẩm'),
                      ),
                      PopupMenuItem(
                        value: _ProductFilter.active,
                        child: Text('Đang hoạt động'),
                      ),
                      PopupMenuItem(
                        value: _ProductFilter.inactive,
                        child: Text('Ngừng hoạt động'),
                      ),
                    ],
                    child: Badge(
                      isLabelVisible: provider.activeFilter != null,
                      child: const Padding(
                        padding: EdgeInsets.all(12),
                        child: Icon(Icons.filter_list),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 24),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  '${AppVi.number(provider.total)} sản phẩm',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
                ),
              ),
            ),
            const SizedBox(height: 8),
            Expanded(child: _buildBody(provider)),
          ],
        ),
      ),
    );
  }

  Widget _buildBody(AdminProductProvider provider) {
    if (provider.isLoading && !provider.hasLoaded) {
      return const AppLoading(message: 'Đang tải sản phẩm...');
    }
    if (provider.error != null && provider.products.isEmpty) {
      return AppErrorView(message: provider.error!, onRetry: _search);
    }
    if (provider.products.isEmpty) {
      return AppEmptyView(
        icon: Icons.inventory_2_outlined,
        title: 'Không tìm thấy sản phẩm',
        message: provider.search.isEmpty
            ? 'Tạo sản phẩm đầu tiên trong danh mục.'
            : 'Thử tên, SKU hoặc nhãn AI khác.',
      );
    }

    return RefreshIndicator(
      onRefresh: _search,
      child: ListView.separated(
        padding: const EdgeInsets.fromLTRB(20, 4, 20, 96),
        itemCount: provider.products.length,
        separatorBuilder: (_, __) => const SizedBox(height: 12),
        itemBuilder: (context, index) {
          final product = provider.products[index];
          return _ProductCard(
            product: product,
            priceLabel: '${_currencyFormat.format(product.unitPrice)} đ',
            isSubmitting: provider.isSubmitting,
            onEdit: () => context.push('/admin/products/${product.id}/edit'),
            onActiveChanged: (active) => _toggleActive(product, active),
          );
        },
      ),
    );
  }
}

class _ProductCard extends StatelessWidget {
  const _ProductCard({
    required this.product,
    required this.priceLabel,
    required this.isSubmitting,
    required this.onEdit,
    required this.onActiveChanged,
  });

  final AdminProductModel product;
  final String priceLabel;
  final bool isSubmitting;
  final VoidCallback onEdit;
  final ValueChanged<bool> onActiveChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final unitLabel = product.unit.toLowerCase() == 'box'
        ? ProductVisuals.unitLabel
        : AppVi.unit(product.unit);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onEdit,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              _ProductThumbnail(product: product),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            product.name,
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                        Switch.adaptive(
                          value: product.isActive,
                          onChanged: isSubmitting ? null : onActiveChanged,
                        ),
                      ],
                    ),
                    Text(
                      product.sku,
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: theme.colorScheme.primary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text('$priceLabel / $unitLabel'),
                    const SizedBox(height: 3),
                    Text(
                      '${AppVi.number(product.unitWeightGrams, decimals: 0)} g/$unitLabel'
                      '${product.aiClass == null ? '' : '  •  AI: ${product.aiClass}'}',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      product.isActive
                          ? 'Hiển thị cho khách hàng'
                          : 'Ngừng hoạt động — ẩn với khách hàng',
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: product.isActive ? Colors.green : Colors.orange,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 4),
              const Padding(
                padding: EdgeInsets.only(top: 4),
                child: Icon(Icons.chevron_right),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ProductThumbnail extends StatelessWidget {
  const _ProductThumbnail({required this.product});

  final AdminProductModel product;

  @override
  Widget build(BuildContext context) {
    final fallback = Container(
      width: 62,
      height: 62,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: ProductVisuals.backgroundForSku(
          product.sku,
          Theme.of(context).colorScheme.surfaceContainerHighest,
        ),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Text(
        ProductVisuals.productEmojiForSku(product.sku) ?? '📦',
        style: const TextStyle(fontSize: 30),
      ),
    );
    final imageUrl = product.imageUrl;
    if (imageUrl == null || imageUrl.isEmpty) return fallback;
    return ClipRRect(
      borderRadius: BorderRadius.circular(14),
      child: Image.network(
        imageUrl,
        width: 62,
        height: 62,
        fit: BoxFit.cover,
        errorBuilder: (_, __, ___) => fallback,
      ),
    );
  }
}
