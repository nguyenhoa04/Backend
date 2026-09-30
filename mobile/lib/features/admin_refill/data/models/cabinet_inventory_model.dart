class CabinetInventoryItemModel {
  final String id;
  final String cabinetId;
  final String sku;
  final String productName;
  final double unitPrice;
  final double unitWeightGrams;
  final int quantity;
  final DateTime createdAt;
  final DateTime updatedAt;

  const CabinetInventoryItemModel({
    required this.id,
    required this.cabinetId,
    required this.sku,
    required this.productName,
    required this.unitPrice,
    required this.unitWeightGrams,
    required this.quantity,
    required this.createdAt,
    required this.updatedAt,
  });

  factory CabinetInventoryItemModel.fromJson(Map<String, dynamic> json) {
    return CabinetInventoryItemModel(
      id: json['id'] as String,
      cabinetId: json['cabinet_id'] as String,
      sku: json['sku'] as String,
      productName: json['product_name'] as String,
      unitPrice: double.parse(json['unit_price'].toString()),
      unitWeightGrams: double.parse(json['unit_weight_grams'].toString()),
      quantity: json['quantity'] as int? ?? 0,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}

class CabinetInventoryModel {
  final String cabinetId;
  final String cabinetCode;
  final String cabinetName;
  final String cabinetStatus;
  final bool hasActiveSession;
  final List<CabinetInventoryItemModel> items;

  const CabinetInventoryModel({
    required this.cabinetId,
    required this.cabinetCode,
    required this.cabinetName,
    required this.cabinetStatus,
    required this.hasActiveSession,
    required this.items,
  });

  factory CabinetInventoryModel.fromJson(Map<String, dynamic> json) {
    return CabinetInventoryModel(
      cabinetId: json['cabinet_id'] as String,
      cabinetCode: json['cabinet_code'] as String,
      cabinetName: json['cabinet_name'] as String,
      cabinetStatus: json['cabinet_status'] as String,
      hasActiveSession: json['has_active_session'] as bool? ?? false,
      items: (json['items'] as List<dynamic>? ?? [])
          .map(
            (item) => CabinetInventoryItemModel.fromJson(
              item as Map<String, dynamic>,
            ),
          )
          .toList(),
    );
  }
}
