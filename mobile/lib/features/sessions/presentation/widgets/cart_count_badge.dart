import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:smart_vending_app/app/theme/app_theme.dart';

class CartCountBadge extends StatelessWidget {
  final int productTypes;
  final int totalQuantity;

  const CartCountBadge({
    super.key,
    required this.productTypes,
    required this.totalQuantity,
  });

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
    decoration: BoxDecoration(
      color: AppTheme.primaryLight,
      borderRadius: BorderRadius.circular(8),
    ),
    child: Text(
      '${AppVi.number(productTypes)} loại · ${AppVi.number(totalQuantity)} sản phẩm',
      style: const TextStyle(
        color: AppTheme.primary,
        fontSize: 12,
        fontWeight: FontWeight.w600,
      ),
    ),
  );
}
