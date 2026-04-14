/// QR access token returned by the backend.
class QrTokenModel {
  final String id;
  final String token;
  final String userId;
  final String cabinetId;
  final String cabinetCode;
  final String status; // valid | used | expired | revoked
  final DateTime expiresAt;
  final DateTime? usedAt;
  final DateTime createdAt;
  final DateTime updatedAt;

  const QrTokenModel({
    required this.id,
    required this.token,
    required this.userId,
    required this.cabinetId,
    required this.cabinetCode,
    required this.status,
    required this.expiresAt,
    this.usedAt,
    required this.createdAt,
    required this.updatedAt,
  });

  factory QrTokenModel.fromJson(Map<String, dynamic> json) {
    return QrTokenModel(
      id: json['id'] as String,
      token: json['token'] as String,
      userId: json['user_id'] as String,
      cabinetId: json['cabinet_id'] as String,
      cabinetCode: json['cabinet_code'] as String,
      status: json['status'] as String,
      expiresAt: DateTime.parse(json['expires_at'] as String),
      usedAt: json['used_at'] != null
          ? DateTime.parse(json['used_at'] as String)
          : null,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }

  /// Whether this token is valid and not yet expired.
  bool get isValid => status == 'valid' && DateTime.now().isBefore(expiresAt);

  /// Whether this token has already been scanned by the cabinet.
  bool get isUsed => status == 'used';

  /// Whether this token has expired.
  bool get isExpired =>
      status == 'expired' || DateTime.now().isAfter(expiresAt);

  /// Seconds remaining until expiry. Returns 0 if already expired.
  int get remainingSeconds {
    final diff = expiresAt.difference(DateTime.now()).inSeconds;
    return diff > 0 ? diff : 0;
  }

  /// User-friendly status label.
  String get statusLabel {
    if (isUsed) return 'Used';
    if (isExpired) return 'Expired';
    if (status == 'revoked') return 'Revoked';
    return 'Valid';
  }
}
