/// Single line item inside an order.
class OrderItemModel {
  final String id;
  final String? productId;
  final String skuSnapshot;
  final String productNameSnapshot;
  final double unitPrice;
  final int quantity;
  final double lineTotal;
  final DateTime createdAt;
  final DateTime updatedAt;

  const OrderItemModel({
    required this.id,
    this.productId,
    required this.skuSnapshot,
    required this.productNameSnapshot,
    required this.unitPrice,
    required this.quantity,
    required this.lineTotal,
    required this.createdAt,
    required this.updatedAt,
  });

  factory OrderItemModel.fromJson(Map<String, dynamic> json) {
    return OrderItemModel(
      id: json['id'] as String,
      productId: json['product_id'] as String?,
      skuSnapshot: json['sku_snapshot'] as String,
      productNameSnapshot: json['product_name_snapshot'] as String,
      unitPrice: double.parse(json['unit_price'].toString()),
      quantity: json['quantity'] as int,
      lineTotal: double.parse(json['line_total'].toString()),
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}
