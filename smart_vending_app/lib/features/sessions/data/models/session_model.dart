/// Shopping session model.
class SessionModel {
  final String id;
  final String sessionCode;
  final String userId;
  final String cabinetId;
  final String? cabinetCode;
  final double totalAmount;
  final String
  status; // created | authorized | unlocked | shopping | pending_checkout | completed | cancelled | failed
  final DateTime? openedAt;
  final DateTime? closedAt;
  final DateTime? completedAt;
  final String? cancelReason;
  final DateTime createdAt;
  final DateTime updatedAt;

  const SessionModel({
    required this.id,
    required this.sessionCode,
    required this.userId,
    required this.cabinetId,
    this.cabinetCode,
    required this.totalAmount,
    required this.status,
    this.openedAt,
    this.closedAt,
    this.completedAt,
    this.cancelReason,
    required this.createdAt,
    required this.updatedAt,
  });

  factory SessionModel.fromJson(Map<String, dynamic> json) {
    return SessionModel(
      id: json['id'] as String,
      sessionCode: json['session_code'] as String,
      userId: json['user_id'] as String,
      cabinetId: json['cabinet_id'] as String,
      cabinetCode: json['cabinet_code'] as String?,
      totalAmount: double.parse(json['total_amount'].toString()),
      status: json['status'] as String,
      openedAt: json['opened_at'] != null
          ? DateTime.parse(json['opened_at'] as String)
          : null,
      closedAt: json['closed_at'] != null
          ? DateTime.parse(json['closed_at'] as String)
          : null,
      completedAt: json['completed_at'] != null
          ? DateTime.parse(json['completed_at'] as String)
          : null,
      cancelReason: json['cancel_reason'] as String?,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }

  bool get isActive => !['completed', 'cancelled', 'failed'].contains(status);
}
