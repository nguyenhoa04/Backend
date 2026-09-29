class CabinetRefillResultItemModel {
  final String sku;
  final String productName;
  final double unitPrice;
  final int quantityBefore;
  final int quantityAdded;
  final int quantityAfter;

  const CabinetRefillResultItemModel({
    required this.sku,
    required this.productName,
    required this.unitPrice,
    required this.quantityBefore,
    required this.quantityAdded,
    required this.quantityAfter,
  });

  factory CabinetRefillResultItemModel.fromJson(Map<String, dynamic> json) {
    return CabinetRefillResultItemModel(
      sku: json['sku'] as String,
      productName: json['product_name'] as String,
      unitPrice: double.parse(json['unit_price'].toString()),
      quantityBefore: json['quantity_before'] as int? ?? 0,
      quantityAdded: json['quantity_added'] as int? ?? 0,
      quantityAfter: json['quantity_after'] as int? ?? 0,
    );
  }
}

class CabinetRefillResponseModel {
  final String refillLogId;
  final String cabinetId;
  final String cabinetCode;
  final bool success;
  final String message;
  final List<CabinetRefillResultItemModel> items;
  final DateTime createdAt;

  const CabinetRefillResponseModel({
    required this.refillLogId,
    required this.cabinetId,
    required this.cabinetCode,
    required this.success,
    required this.message,
    required this.items,
    required this.createdAt,
  });

  factory CabinetRefillResponseModel.fromJson(Map<String, dynamic> json) {
    return CabinetRefillResponseModel(
      refillLogId: json['refill_log_id'] as String,
      cabinetId: json['cabinet_id'] as String,
      cabinetCode: json['cabinet_code'] as String,
      success: json['success'] as bool? ?? false,
      message: json['message'] as String? ?? '',
      items: (json['items'] as List<dynamic>? ?? [])
          .map(
            (item) => CabinetRefillResultItemModel.fromJson(
              item as Map<String, dynamic>,
            ),
          )
          .toList(),
      createdAt: DateTime.parse(json['created_at'] as String),
    );
  }
}
