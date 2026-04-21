class CabinetRefillLogItemModel {
  final String id;
  final String sku;
  final String productName;
  final double unitPrice;
  final int quantityAdded;
  final DateTime createdAt;
  final DateTime updatedAt;

  const CabinetRefillLogItemModel({
    required this.id,
    required this.sku,
    required this.productName,
    required this.unitPrice,
    required this.quantityAdded,
    required this.createdAt,
    required this.updatedAt,
  });

  factory CabinetRefillLogItemModel.fromJson(Map<String, dynamic> json) {
    return CabinetRefillLogItemModel(
      id: json['id'] as String,
      sku: json['sku'] as String,
      productName: json['product_name'] as String,
      unitPrice: double.parse(json['unit_price'].toString()),
      quantityAdded: json['quantity_added'] as int? ?? 0,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}

class CabinetRefillLogModel {
  final String id;
  final String cabinetId;
  final String adminUserId;
  final String? adminUserName;
  final String? note;
  final List<CabinetRefillLogItemModel> items;
  final DateTime createdAt;
  final DateTime updatedAt;

  const CabinetRefillLogModel({
    required this.id,
    required this.cabinetId,
    required this.adminUserId,
    this.adminUserName,
    this.note,
    required this.items,
    required this.createdAt,
    required this.updatedAt,
  });

  factory CabinetRefillLogModel.fromJson(Map<String, dynamic> json) {
    return CabinetRefillLogModel(
      id: json['id'] as String,
      cabinetId: json['cabinet_id'] as String,
      adminUserId: json['admin_user_id'] as String,
      adminUserName: json['admin_user_name'] as String?,
      note: json['note'] as String?,
      items: (json['items'] as List<dynamic>? ?? [])
          .map(
            (item) => CabinetRefillLogItemModel.fromJson(
              item as Map<String, dynamic>,
            ),
          )
          .toList(),
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}
