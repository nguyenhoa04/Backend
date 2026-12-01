import 'package:smart_vending_app/features/debt/data/models/debt_models.dart'
    show vndFromJson;
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'session_model.dart';

/// Authoritative backend lifecycle snapshot; progress is not a payment result.
class SessionLifecycleModel {
  final String sessionId;
  final String status;
  final String sessionStatus;
  final String? orderId;
  final String? paymentStatus;
  final String? paymentMethod;
  final int? externalPaid;
  final String? failureCode;
  final String? failureReason;
  final int? total;
  final int? charged;
  final int? debtOriginal;
  final int? debtRemaining;
  final String? debtId;
  final String? settlementState;
  final int? walletBalanceAfter;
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
    this.paymentMethod,
    this.externalPaid,
    this.failureCode,
    this.failureReason,
    this.total,
    this.charged,
    this.debtOriginal,
    this.debtRemaining,
    this.debtId,
    this.settlementState,
    this.walletBalanceAfter,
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
        paymentMethod: json['payment_method'] as String?,
        externalPaid: json['external_paid'] == null
            ? null
            : vndFromJson(json['external_paid']),
        lifecycleVersion: json['lifecycle_version'] as int?,
        cartVersion: json['cart_version'] as int?,
        walletBalance: json['wallet_balance'] == null
            ? null
            : double.parse(json['wallet_balance'].toString()),
        trace: json['trace'] as Map<String, dynamic>?,
        failureCode: json['failure_code'] as String?,
        failureReason: json['failure_reason'] as String?,
        total: json['total'] == null ? null : vndFromJson(json['total']),
        charged: json['charged'] == null ? null : vndFromJson(json['charged']),
        debtOriginal: json['debt_original'] == null
            ? null
            : vndFromJson(json['debt_original']),
        debtRemaining: json['debt_remaining'] == null
            ? null
            : vndFromJson(json['debt_remaining']),
        debtId: json['debt_id'] as String?,
        settlementState: json['settlement_state'] as String?,
        walletBalanceAfter: json['wallet_balance_after'] == null
            ? null
            : vndFromJson(json['wallet_balance_after']),
        finalAmount: double.parse(json['final_amount'].toString()),
        updatedAt: DateTime.parse(json['updated_at'] as String),
        session: json['session'] is Map<String, dynamic>
            ? SessionModel.fromJson(json['session'])
            : null,
        order: json['order'] is Map<String, dynamic>
            ? OrderModel.fromJson(json['order'])
            : null,
      );

  bool get isDebtBacked =>
      debtId != null ||
      (debtOriginal ?? 0) > 0 ||
      paymentStatus == 'partially_paid';

  bool get hasVerifiedDebtSettlement =>
      (settlementState == 'SETTLED_WITH_DEBT' ||
          (settlementState == 'FULLY_PAID' && debtRemaining == 0)) &&
      debtId != null &&
      total != null &&
      charged != null &&
      debtOriginal != null &&
      debtRemaining != null &&
      charged! >= 0 &&
      debtOriginal! > 0 &&
      debtRemaining! >= 0 &&
      debtRemaining! <= debtOriginal! &&
      charged! + debtOriginal! == total! &&
      switch (paymentStatus) {
        'paid' => debtRemaining == 0,
        'partially_paid' => debtRemaining! > 0,
        'unpaid' => charged == 0 && debtRemaining == debtOriginal,
        _ => false,
      };

  bool get isCompleted =>
      status == 'completed' &&
      sessionStatus == 'completed' &&
      (isDebtBacked
          ? hasVerifiedDebtSettlement
          : paymentStatus == 'paid' || (orderId == null && finalAmount == 0));
}
