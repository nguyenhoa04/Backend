import 'package:smart_vending_app/features/debt/data/models/debt_models.dart'
    show vndFromJson;

class PayosTopupModel {
  final String id, userId, requestKey, status, description;
  final int amount;
  final String? note, checkoutUrl, qrCode, transactionId, failureReason;
  final int? paidAmount, walletBalanceAfter, debtApplied;
  final bool sandbox;
  final DateTime expiresAt;

  const PayosTopupModel({
    required this.id,
    required this.userId,
    required this.requestKey,
    required this.status,
    required this.amount,
    required this.description,
    required this.expiresAt,
    this.note,
    this.checkoutUrl,
    this.qrCode,
    this.transactionId,
    this.failureReason,
    this.paidAmount,
    this.walletBalanceAfter,
    this.debtApplied,
    this.sandbox = false,
  });

  factory PayosTopupModel.fromJson(Map<String, dynamic> json) =>
      PayosTopupModel(
        id: json['id'] as String,
        userId: json['user_id'] as String,
        requestKey: json['idempotency_key'] as String,
        status: json['status'] as String,
        amount: vndFromJson(json['amount']),
        description: json['description'] as String,
        expiresAt: DateTime.parse(json['expired_at'] as String),
        note: json['note'] as String?,
        checkoutUrl: json['checkout_url'] as String?,
        qrCode: json['qr_code'] as String?,
        transactionId: json['wallet_transaction_id'] as String?,
        failureReason: json['failure_reason'] as String?,
        paidAmount: json['paid_amount'] == null
            ? null
            : vndFromJson(json['paid_amount']),
        walletBalanceAfter: json['wallet_balance_after'] == null
            ? null
            : vndFromJson(json['wallet_balance_after']),
        debtApplied: json['debt_applied'] == null
            ? null
            : vndFromJson(json['debt_applied']),
        sandbox: json['is_sandbox'] == true,
      );

  bool get credited =>
      status == 'CREDITED' &&
      transactionId != null &&
      transactionId!.isNotEmpty &&
      paidAmount == amount &&
      walletBalanceAfter != null &&
      walletBalanceAfter! >= 0 &&
      debtApplied != null &&
      debtApplied! >= 0 &&
      debtApplied! <= amount;
  bool get closed => status == 'CANCELLED' || status == 'EXPIRED';
  bool get needsReview =>
      {'PAID', 'FAILED', 'AMOUNT_MISMATCH'}.contains(status) ||
      (status == 'CREDITED' && !credited);
  bool get canPay =>
      {'PENDING', 'PROCESSING', 'UNDERPAID'}.contains(status) &&
      failureReason == null;

  Uri? get safeCheckoutUri {
    final uri = Uri.tryParse(checkoutUrl ?? '');
    if (uri == null || uri.userInfo.isNotEmpty) return null;
    if (uri.scheme == 'https' && uri.host == 'pay.payos.vn') return uri;
    if (sandbox &&
        uri.scheme == 'http' &&
        {'localhost', '127.0.0.1', '::1'}.contains(uri.host)) {
      return uri;
    }
    return null;
  }
}
