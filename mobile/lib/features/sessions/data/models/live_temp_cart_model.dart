class LiveTempCartItemModel {
  final String? productId;
  final String sku;
  final String name;
  final int quantity;
  final double unitPrice;
  final double unitWeightGrams;

  const LiveTempCartItemModel({
    required this.productId,
    required this.sku,
    required this.name,
    required this.quantity,
    required this.unitPrice,
    required this.unitWeightGrams,
  });

  factory LiveTempCartItemModel.fromJson(Map<String, dynamic> json) {
    return LiveTempCartItemModel(
      productId: json['product_id'] as String?,
      sku: json['sku'] as String,
      name: json['name'] as String,
      quantity: json['quantity'] as int,
      unitPrice: double.parse(json['unit_price'].toString()),
      unitWeightGrams: double.parse(json['unit_weight_grams'].toString()),
    );
  }

  double get subtotal => unitPrice * quantity;
}

class LiveTempCartModel {
  final String sessionId;
  final String snapshotVersion;
  final int totalQuantity;
  final double subtotal;
  final DateTime updatedAt;
  final List<LiveTempCartItemModel> items;
  final Map<String, dynamic> latencyTrace;

  const LiveTempCartModel({
    required this.sessionId,
    required this.snapshotVersion,
    required this.totalQuantity,
    required this.subtotal,
    required this.updatedAt,
    required this.items,
    this.latencyTrace = const {},
  });

  factory LiveTempCartModel.fromJson(Map<String, dynamic> json) {
    final items = (json['items'] as List<dynamic>? ?? [])
        .map(
          (item) =>
              LiveTempCartItemModel.fromJson(item as Map<String, dynamic>),
        )
        .toList();

    return LiveTempCartModel(
      sessionId: json['session_id'] as String,
      snapshotVersion: json['snapshot_version'] as String,
      totalQuantity: json['total_quantity'] as int,
      subtotal: double.parse(json['subtotal'].toString()),
      updatedAt: DateTime.parse(json['updated_at'] as String),
      items: items,
      latencyTrace: json['latency_trace'] is Map<String, dynamic>
          ? json['latency_trace'] as Map<String, dynamic>
          : const {},
    );
  }
}
