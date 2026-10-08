import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'session_model.dart';

/// Authoritative backend lifecycle snapshot; progress is not a payment result.
class SessionLifecycleModel {
  final String sessionId;
  final String status;
  final String sessionStatus;
  final String? orderId;
  final String? paymentStatus;
  final String? failureCode;
  final String? failureReason;
  final double finalAmount;
  final DateTime updatedAt;
  final SessionModel? session;
  final OrderModel? order;
  final int? lifecycleVersion;
  final int? cartVersion;
  final double? walletBalance;
  final Map<String, dynamic>? trace;

  const SessionLifecycleModel({
    required this.sessionId,
    required this.status,
    required this.sessionStatus,
    this.orderId,
    this.paymentStatus,
    this.failureCode,
    this.failureReason,
    required this.finalAmount,
    required this.updatedAt,
    this.session,
    this.order,
    this.lifecycleVersion,
    this.cartVersion,
    this.walletBalance,
    this.trace,
  });

  factory SessionLifecycleModel.fromJson(Map<String, dynamic> json) =>
      SessionLifecycleModel(
        sessionId: json['session_id'] as String,
        status: json['status'] as String,
        sessionStatus: json['session_status'] as String,
        orderId: json['order_id'] as String?,
        paymentStatus: json['payment_status'] as String?,
        lifecycleVersion: json['lifecycle_version'] as int?,
        cartVersion: json['cart_version'] as int?,
        walletBalance: json['wallet_balance'] == null
            ? null
            : double.parse(json['wallet_balance'].toString()),
        trace: json['trace'] as Map<String, dynamic>?,
        failureCode: json['failure_code'] as String?,
        failureReason: json['failure_reason'] as String?,
        finalAmount: double.parse(json['final_amount'].toString()),
        updatedAt: DateTime.parse(json['updated_at'] as String),
        session: json['session'] is Map<String, dynamic>
            ? SessionModel.fromJson(json['session'])
            : null,
        order: json['order'] is Map<String, dynamic>
            ? OrderModel.fromJson(json['order'])
            : null,
      );

  bool get isCompleted =>
      status == 'completed' &&
      sessionStatus == 'completed' &&
      (paymentStatus == 'paid' || (orderId == null && finalAmount == 0));
}
