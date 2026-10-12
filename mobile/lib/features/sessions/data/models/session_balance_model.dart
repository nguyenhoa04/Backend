/// All amounts and warning decisions originate at the Backend.
class SessionBalanceModel {
  final String sessionId;
  final int cartVersion;
  final int walletVersion;
  final int? walletBalance;
  final int cartTotal;
  final int shortfallAmount;
  final bool insufficientBalance;

  const SessionBalanceModel({
    required this.sessionId,
    required this.cartVersion,
    required this.walletVersion,
    required this.walletBalance,
    required this.cartTotal,
    required this.shortfallAmount,
    required this.insufficientBalance,
  });

  factory SessionBalanceModel.fromJson(Map<String, dynamic> json) {
    int money(dynamic value) {
      final amount = num.parse(value.toString());
      if (amount != amount.toInt()) {
        throw const FormatException('VND must be a whole amount');
      }
      return amount.toInt();
    }

    return SessionBalanceModel(
      sessionId: json['session_id'] as String,
      cartVersion: json['cart_version'] as int,
      walletVersion: json['wallet_version'] as int,
      walletBalance: json['wallet_balance'] == null
          ? null
          : money(json['wallet_balance']),
      cartTotal: money(json['cart_total']),
      shortfallAmount: money(json['shortfall_amount']),
      insufficientBalance: json['insufficient_balance'] as bool,
    );
  }

  bool isNewerThan(SessionBalanceModel other) =>
      sessionId == other.sessionId &&
      cartVersion >= other.cartVersion &&
      walletVersion >= other.walletVersion &&
      (cartVersion > other.cartVersion || walletVersion > other.walletVersion);
}
