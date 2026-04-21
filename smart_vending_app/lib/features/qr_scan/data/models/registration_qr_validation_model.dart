class RegistrationQrValidationModel {
  final bool valid;
  final bool canRegister;
  final String message;
  final RegistrationQrContextModel? context;

  const RegistrationQrValidationModel({
    required this.valid,
    required this.canRegister,
    required this.message,
    this.context,
  });

  factory RegistrationQrValidationModel.fromJson(Map<String, dynamic> json) {
    return RegistrationQrValidationModel(
      valid: json['valid'] as bool? ?? false,
      canRegister: json['can_register'] as bool? ?? false,
      message: json['message'] as String? ?? '',
      context: json['context'] is Map<String, dynamic>
          ? RegistrationQrContextModel.fromJson(
              json['context'] as Map<String, dynamic>,
            )
          : null,
    );
  }
}

class RegistrationQrContextModel {
  final String id;
  final String token;
  final String cabinetId;
  final String? cabinetCode;
  final String? cabinetName;
  final String status;
  final DateTime? expiresAt;
  final int? maxUses;
  final int usedCount;

  const RegistrationQrContextModel({
    required this.id,
    required this.token,
    required this.cabinetId,
    this.cabinetCode,
    this.cabinetName,
    required this.status,
    this.expiresAt,
    this.maxUses,
    required this.usedCount,
  });

  factory RegistrationQrContextModel.fromJson(Map<String, dynamic> json) {
    return RegistrationQrContextModel(
      id: json['id'] as String,
      token: json['token'] as String,
      cabinetId: json['cabinet_id'] as String,
      cabinetCode: json['cabinet_code'] as String?,
      cabinetName: json['cabinet_name'] as String?,
      status: json['status'] as String,
      expiresAt: json['expires_at'] != null
          ? DateTime.parse(json['expires_at'] as String)
          : null,
      maxUses: json['max_uses'] as int?,
      usedCount: json['used_count'] as int? ?? 0,
    );
  }
}
