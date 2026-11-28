int vndFromJson(Object? value) {
  if (value is int) return value;
  throw FormatException('Backend must return integer VND amounts: $value');
}

class DebtSummary {
  final int outstandingDebtTotal;
  final int? walletBalance;
  final int minimumBalance;
  final int requiredTopup;
  final bool purchaseEligible;
  final List<String> eligibilityReasons;
  final bool debtSettlementEnabled;
  final bool termsAccepted;
  final bool termsAcceptanceRequired;
  final String termsVersion;
  final List<String> blockers;
  final String? primaryReason;
  final bool termsRequired;

  const DebtSummary({
    required this.outstandingDebtTotal,
    required this.walletBalance,
    required this.minimumBalance,
    required this.requiredTopup,
    required this.purchaseEligible,
    required this.eligibilityReasons,
    required this.debtSettlementEnabled,
    required this.termsAccepted,
    required this.termsAcceptanceRequired,
    required this.termsVersion,
    this.blockers = const [],
    this.primaryReason,
    this.termsRequired = false,
  });

  factory DebtSummary.fromJson(Map<String, dynamic> json) => DebtSummary(
    outstandingDebtTotal: vndFromJson(json['outstanding_debt_total']),
    walletBalance: json['wallet_balance'] == null
        ? null
        : vndFromJson(json['wallet_balance']),
    minimumBalance: vndFromJson(json['minimum_balance']),
    requiredTopup: vndFromJson(json['required_topup']),
    purchaseEligible: json['purchase_eligible'] as bool,
    eligibilityReasons: (json['eligibility_reasons'] as List<dynamic>)
        .cast<String>(),
    debtSettlementEnabled: json['debt_settlement_enabled'] as bool,
    termsAccepted: json['terms_accepted'] as bool,
    termsAcceptanceRequired: json['terms_acceptance_required'] as bool,
    termsVersion: json['terms_version'] as String,
    blockers: (json['blockers'] as List<dynamic>? ?? []).cast<String>(),
    primaryReason: json['primary_reason'] as String?,
    termsRequired:
        json['terms_required'] as bool? ??
        (json['terms_acceptance_required'] == true &&
            json['terms_accepted'] != true),
  );
}

class PurchaseTerms {
  final String mode;
  final String version;
  final String? documentUrl;
  final String? documentSha256;
  final String? documentId;
  final String? contentEncoding;
  final int generation;
  final bool requiredForPurchase;

  const PurchaseTerms({
    this.mode = 'official',
    required this.version,
    this.documentUrl,
    this.documentSha256,
    this.documentId,
    this.contentEncoding,
    this.generation = 0,
    required this.requiredForPurchase,
  });

  bool get isApproved =>
      mode == 'official' &&
      documentId != null &&
      documentUrl != null &&
      documentSha256 != null &&
      contentEncoding == 'utf8-plain-text-v1';
  String get identity =>
      '$documentId|$version|$documentUrl|$documentSha256|$generation';

  factory PurchaseTerms.fromJson(Map<String, dynamic> json) {
    final approved = json['approved_document'] as Map<String, dynamic>?;
    return PurchaseTerms(
      mode: json['mode'] as String? ?? 'official',
      version:
          approved?['terms_version'] as String? ??
          json['terms_version'] as String,
      documentId: approved?['id'] as String?,
      documentUrl: approved?['document_url'] as String?,
      documentSha256: approved?['document_sha256'] as String?,
      contentEncoding: approved?['content_encoding'] as String?,
      generation: json['generation'] as int? ?? 0,
      requiredForPurchase: json['acceptance_required_for_purchase'] as bool,
    );
  }
}

class DebtRepayment {
  final String id;
  final String debtId;
  final String walletTransactionId;
  final String? topupId;
  final int amount;
  final DateTime repaidAt;

  const DebtRepayment({
    required this.id,
    required this.debtId,
    required this.walletTransactionId,
    this.topupId,
    required this.amount,
    required this.repaidAt,
  });

  factory DebtRepayment.fromJson(Map<String, dynamic> json) => DebtRepayment(
    id: json['id'] as String,
    debtId: json['debt_id'] as String,
    walletTransactionId: json['wallet_transaction_id'] as String,
    topupId: json['topup_id'] as String?,
    amount: vndFromJson(json['amount']),
    repaidAt: DateTime.parse(json['repaid_at'] as String),
  );
}

class DebtRecord {
  final String id;
  final String orderId;
  final String? sessionId;
  final int originalAmount;
  final int remainingAmount;
  final String status;
  final DateTime? dueAt;
  final DateTime? writtenOffAt;
  final DateTime createdAt;
  final List<DebtRepayment> repayments;

  const DebtRecord({
    required this.id,
    required this.orderId,
    this.sessionId,
    required this.originalAmount,
    required this.remainingAmount,
    required this.status,
    this.dueAt,
    this.writtenOffAt,
    required this.createdAt,
    required this.repayments,
  });

  factory DebtRecord.fromJson(Map<String, dynamic> json) => DebtRecord(
    id: json['id'] as String,
    orderId: json['order_id'] as String,
    sessionId: json['session_id'] as String?,
    originalAmount: vndFromJson(json['original_amount']),
    remainingAmount: vndFromJson(json['remaining_amount']),
    status: json['status'] as String,
    dueAt: json['due_at'] == null
        ? null
        : DateTime.parse(json['due_at'] as String),
    writtenOffAt: json['written_off_at'] == null
        ? null
        : DateTime.parse(json['written_off_at'] as String),
    createdAt: DateTime.parse(json['created_at'] as String),
    repayments: (json['repayments'] as List<dynamic>? ?? [])
        .map((item) => DebtRepayment.fromJson(item as Map<String, dynamic>))
        .toList(),
  );
}
