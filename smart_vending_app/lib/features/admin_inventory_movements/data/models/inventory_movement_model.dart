class InventoryMovementModel {
  const InventoryMovementModel({
    required this.id,
    required this.cabinetId,
    required this.cabinetCode,
    required this.cabinetName,
    required this.productId,
    required this.productSku,
    required this.productName,
    required this.productUnit,
    required this.movementType,
    required this.quantityDelta,
    required this.quantityBefore,
    required this.quantityAfter,
    required this.createdAt,
    required this.updatedAt,
    this.cabinetInventoryId,
    this.sessionId,
    this.orderId,
    this.refillLogId,
    this.actorUserId,
    this.actorUserName,
    this.referenceCode,
    this.reason,
  });

  final String id;
  final String cabinetId;
  final String cabinetCode;
  final String cabinetName;
  final String? cabinetInventoryId;
  final String productId;
  final String productSku;
  final String productName;
  final String productUnit;
  final String? sessionId;
  final String? orderId;
  final String? refillLogId;
  final String? actorUserId;
  final String? actorUserName;
  final String movementType;
  final int quantityDelta;
  final int quantityBefore;
  final int quantityAfter;
  final String? referenceCode;
  final String? reason;
  final DateTime createdAt;
  final DateTime updatedAt;

  factory InventoryMovementModel.fromJson(Map<String, dynamic> json) {
    return InventoryMovementModel(
      id: json['id'] as String,
      cabinetId: json['cabinet_id'] as String,
      cabinetCode: json['cabinet_code'] as String,
      cabinetName: json['cabinet_name'] as String,
      cabinetInventoryId: json['cabinet_inventory_id'] as String?,
      productId: json['product_id'] as String,
      productSku: json['product_sku'] as String,
      productName: json['product_name'] as String,
      productUnit: json['product_unit'] as String,
      sessionId: json['session_id'] as String?,
      orderId: json['order_id'] as String?,
      refillLogId: json['refill_log_id'] as String?,
      actorUserId: json['actor_user_id'] as String?,
      actorUserName: json['actor_user_name'] as String?,
      movementType: json['movement_type'] as String,
      quantityDelta: json['quantity_delta'] as int,
      quantityBefore: json['quantity_before'] as int,
      quantityAfter: json['quantity_after'] as int,
      referenceCode: json['reference_code'] as String?,
      reason: json['reason'] as String?,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}

class InventoryMovementPageModel {
  const InventoryMovementPageModel({
    required this.items,
    required this.total,
    required this.totalQuantityIn,
    required this.totalQuantityOut,
  });

  final List<InventoryMovementModel> items;
  final int total;
  final int totalQuantityIn;
  final int totalQuantityOut;

  factory InventoryMovementPageModel.fromJson(Map<String, dynamic> json) {
    final rawItems = json['items'] as List<dynamic>? ?? [];
    return InventoryMovementPageModel(
      items: rawItems
          .map(
            (item) =>
                InventoryMovementModel.fromJson(item as Map<String, dynamic>),
          )
          .toList(),
      total: json['total'] as int? ?? rawItems.length,
      totalQuantityIn: json['total_quantity_in'] as int? ?? 0,
      totalQuantityOut: json['total_quantity_out'] as int? ?? 0,
    );
  }
}
