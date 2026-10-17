import 'package:smart_vending_app/core/money/vnd.dart';

/// Client‑side representation of a wallet.
class WalletModel {
  final String id;
  final String userId;
  final double balance;
  final int? balanceVnd;
  final String currency;
  final bool isActive;
  final DateTime createdAt;
  final DateTime updatedAt;

  const WalletModel({
    required this.id,
    required this.userId,
    required this.balance,
    this.balanceVnd,
    required this.currency,
    required this.isActive,
    required this.createdAt,
    required this.updatedAt,
  });

  factory WalletModel.fromJson(Map<String, dynamic> json) {
    return WalletModel(
      id: json['id'] as String,
      userId: json['user_id'] as String,
      balance: double.parse(json['balance'].toString()),
      balanceVnd: wholeVndOrNull(json['balance']),
      currency: json['currency'] as String,
      isActive: json['is_active'] as bool,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}
