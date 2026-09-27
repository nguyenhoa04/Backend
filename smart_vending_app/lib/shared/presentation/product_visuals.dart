import 'package:flutter/material.dart';

class ProductVisuals {
  ProductVisuals._();

  static const String unitLabel = 'sản phẩm';

  static String? productEmojiForSku(String sku) {
    return switch (sku.trim().toLowerCase()) {
      'milo' => '🧃',
      'th_milk' => '🥛',
      'ovaltine' => '🧃',
      'vinamilk_chocolate' => '🍫',
      'vinamilk_less_sugar' => '🥛',
      _ => null,
    };
  }

  static Color backgroundForSku(String sku, Color fallback) {
    return switch (sku.trim().toLowerCase()) {
      'milo' => const Color(0xFFDDF1E3),
      'th_milk' => const Color(0xFFE4F2FF),
      'ovaltine' => const Color(0xFFFFE3C2),
      'vinamilk_chocolate' => const Color(0xFFE8D5C4),
      'vinamilk_less_sugar' => const Color(0xFFD9F2FF),
      _ => fallback,
    };
  }

  /// Returns the local asset image path for a given SKU, or null if not found.
  static String? assetImageForSku(String sku) => null;
}
