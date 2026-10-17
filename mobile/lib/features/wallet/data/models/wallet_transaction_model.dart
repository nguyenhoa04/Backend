import 'package:smart_vending_app/core/money/vnd.dart';

/// Client‑side wallet transaction.
class WalletTransactionModel {
  final String id;
  final String walletId;
  final String? orderId;
  final String transactionCode;
  final String transactionType; // topup | purchase | refund | adjustment
  final String? direction; // credit | debit
  final String status; // pending | completed | failed | canceled
  final double amount;
  final double balanceBefore;
  final double balanceAfter;
  final int? balanceAfterVnd;
  final int? amountVnd;
  final String? description;
  final DateTime createdAt;
  final DateTime updatedAt;

  const WalletTransactionModel({
    required this.id,
    required this.walletId,
    this.orderId,
    required this.transactionCode,
    required this.transactionType,
    this.direction,
    required this.status,
    required this.amount,
    required this.balanceBefore,
    required this.balanceAfter,
    this.balanceAfterVnd,
    this.amountVnd,
    this.description,
    required this.createdAt,
    required this.updatedAt,
  });

  factory WalletTransactionModel.fromJson(Map<String, dynamic> json) {
    return WalletTransactionModel(
      id: json['id'] as String,
      walletId: json['wallet_id'] as String,
      orderId: json['order_id'] as String?,
      transactionCode: json['transaction_code'] as String,
      transactionType: json['transaction_type'] as String,
      direction: json['direction'] as String?,
      status: json['status'] as String,
      amount: double.parse(json['amount'].toString()),
      balanceBefore: double.parse(json['balance_before'].toString()),
      balanceAfter: double.parse(json['balance_after'].toString()),
      balanceAfterVnd: wholeVndOrNull(json['balance_after']),
      amountVnd: wholeVndOrNull(json['amount']),
      description: json['description'] as String?,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}
