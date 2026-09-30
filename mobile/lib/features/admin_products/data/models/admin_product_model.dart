class AdminProductModel {
  const AdminProductModel({
    required this.id,
    required this.sku,
    required this.name,
    required this.unit,
    required this.unitPrice,
    required this.unitWeightGrams,
    required this.isActive,
    required this.createdAt,
    required this.updatedAt,
    this.aiClass,
    this.imageUrl,
  });

  final String id;
  final String sku;
  final String name;
  final String? aiClass;
  final String unit;
  final double unitPrice;
  final double unitWeightGrams;
  final String? imageUrl;
  final bool isActive;
  final DateTime createdAt;
  final DateTime updatedAt;

  factory AdminProductModel.fromJson(Map<String, dynamic> json) {
    return AdminProductModel(
      id: json['id'] as String,
      sku: json['sku'] as String,
      name: json['name'] as String,
      aiClass: json['ai_class'] as String?,
      unit: json['unit'] as String,
      unitPrice: _toDouble(json['unit_price']),
      unitWeightGrams: _toDouble(json['unit_weight_grams']),
      imageUrl: json['image_url'] as String?,
      isActive: json['is_active'] as bool,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }

  static double _toDouble(dynamic value) {
    if (value is num) return value.toDouble();
    return double.parse(value as String);
  }
}
