class AdminCabinetModel {
  final String id;
  final String cabinetCode;
  final String name;
  final String? deviceCode;
  final String status;
  final DateTime createdAt;
  final DateTime updatedAt;

  const AdminCabinetModel({
    required this.id,
    required this.cabinetCode,
    required this.name,
    this.deviceCode,
    required this.status,
    required this.createdAt,
    required this.updatedAt,
  });

  factory AdminCabinetModel.fromJson(Map<String, dynamic> json) {
    return AdminCabinetModel(
      id: json['id'] as String,
      cabinetCode: json['cabinet_code'] as String,
      name: json['name'] as String,
      deviceCode: json['device_code'] as String?,
      status: json['status'] as String,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}
