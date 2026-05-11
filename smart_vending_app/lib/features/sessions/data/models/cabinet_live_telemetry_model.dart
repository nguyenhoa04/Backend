class EstimatedWeightItemModel {
  final String sku;
  final String name;
  final double unitPrice;
  final int quantity;
  final double matchedWeightG;
  final double residualG;

  const EstimatedWeightItemModel({
    required this.sku,
    required this.name,
    required this.unitPrice,
    required this.quantity,
    required this.matchedWeightG,
    required this.residualG,
  });

  factory EstimatedWeightItemModel.fromJson(Map<String, dynamic> json) {
    return EstimatedWeightItemModel(
      sku: json['sku'] as String,
      name: json['name'] as String,
      unitPrice: double.parse(json['unit_price'].toString()),
      quantity: json['quantity'] as int,
      matchedWeightG: double.parse(json['matched_weight_g'].toString()),
      residualG: double.parse(json['residual_g'].toString()),
    );
  }

  double get estimatedTotalPrice => unitPrice * quantity;
}

class CabinetLiveTelemetryModel {
  final String cabinetId;
  final String? sessionId;
  final DateTime deviceTimestamp;
  final DateTime updatedAt;
  final bool isOnline;
  final String? doorState;
  final String? lockState;
  final String? relayState;
  final double? currentWeightG;
  final double? stableWeightG;
  final double? baselineWeightG;
  final bool isWeightStable;
  final EstimatedWeightItemModel? estimatedItem;

  const CabinetLiveTelemetryModel({
    required this.cabinetId,
    required this.sessionId,
    required this.deviceTimestamp,
    required this.updatedAt,
    required this.isOnline,
    required this.doorState,
    required this.lockState,
    required this.relayState,
    required this.currentWeightG,
    required this.stableWeightG,
    required this.baselineWeightG,
    required this.isWeightStable,
    required this.estimatedItem,
  });

  factory CabinetLiveTelemetryModel.fromJson(Map<String, dynamic> json) {
    return CabinetLiveTelemetryModel(
      cabinetId: json['cabinet_id'] as String,
      sessionId: json['session_id'] as String?,
      deviceTimestamp: DateTime.parse(json['device_timestamp'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
      isOnline: json['is_online'] as bool? ?? false,
      doorState: json['door_state'] as String?,
      lockState: json['lock_state'] as String?,
      relayState: json['relay_state'] as String?,
      currentWeightG: json['current_weight_g'] == null
          ? null
          : double.parse(json['current_weight_g'].toString()),
      stableWeightG: json['stable_weight_g'] == null
          ? null
          : double.parse(json['stable_weight_g'].toString()),
      baselineWeightG: json['baseline_weight_g'] == null
          ? null
          : double.parse(json['baseline_weight_g'].toString()),
      isWeightStable: json['is_weight_stable'] as bool? ?? false,
      estimatedItem: json['estimated_item'] == null
          ? null
          : EstimatedWeightItemModel.fromJson(
              json['estimated_item'] as Map<String, dynamic>,
            ),
    );
  }
}
