class OpenCabinetSessionModel {
  final String sessionId;
  final String cabinetId;
  final DateTime openedAt;
  final String status;

  const OpenCabinetSessionModel({
    required this.sessionId,
    required this.cabinetId,
    required this.openedAt,
    required this.status,
  });

  factory OpenCabinetSessionModel.fromJson(Map<String, dynamic> json) {
    return OpenCabinetSessionModel(
      sessionId: json['session_id'] as String,
      cabinetId: json['cabinet_id'] as String,
      openedAt: DateTime.parse(json['opened_at'] as String),
      status: json['status'] as String,
    );
  }
}
