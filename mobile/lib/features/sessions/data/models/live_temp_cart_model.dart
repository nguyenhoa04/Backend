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
  final int? cartVersion;
  final int totalQuantity;
  final double subtotal;
  final DateTime updatedAt;
  final List<LiveTempCartItemModel> items;
  final Map<String, dynamic> latencyTrace;

  const LiveTempCartModel({
    required this.sessionId,
    required this.snapshotVersion,
    this.cartVersion,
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
      cartVersion: json['cart_version'] as int?,
      totalQuantity: json['total_quantity'] as int,
      subtotal: double.parse(json['subtotal'].toString()),
      updatedAt: _parseUpdatedAtUtc(json['updated_at'] as String),
      items: items,
      latencyTrace: json['latency_trace'] is Map<String, dynamic>
          ? json['latency_trace'] as Map<String, dynamic>
          : const {},
    );
  }

  // Backend pi_event snapshots use this existing version prefix. At equal
  // timestamps (SQLite has second precision), keep event evidence over fallback.
  bool get isAuthoritative => snapshotVersion.startsWith('event:');

  static DateTime _parseUpdatedAtUtc(String raw) {
    final value = raw.trim();
    final hasTime = RegExp(r'[tT ]').hasMatch(value);
    final hasTimezone =
        hasTime && RegExp(r'(?:[zZ]|[+-]\d{2}(?::?\d{2})?)$').hasMatch(value);
    // Appending Z before parsing avoids device-local/DST interpretation of
    // legacy timezone-less SQLite timestamps. Explicit offsets retain their instant.
    return DateTime.parse(hasTimezone ? value : '${value}Z').toUtc();
  }
}
