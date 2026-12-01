import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/payos_topup_model.dart';

/// Handles wallet‑related API calls.
class WalletRepository {
  final ApiClient _api;

  WalletRepository({required ApiClient api}) : _api = api;

  Future<PayosTopupModel> createPayosTopup({
    required int amount,
    required String idempotencyKey,
    String? description,
  }) async {
    final response = await _api.post(
      '/wallets/me/topups/payos',
      data: {'amount': amount, 'description': description},
      headers: {'Idempotency-Key': idempotencyKey},
    );
    return PayosTopupModel.fromJson(response.data as Map<String, dynamic>);
  }

  Future<PayosTopupModel?> pendingPayosTopup() async {
    final response = await _api.get('/wallets/me/topups/payos/pending');
    final data = (response.data as Map<String, dynamic>)['topup'];
    return data == null
        ? null
        : PayosTopupModel.fromJson(data as Map<String, dynamic>);
  }

  Future<PayosTopupModel> refreshPayosTopup(String id) async {
    final response = await _api.get('/wallets/me/topups/payos/$id');
    return PayosTopupModel.fromJson(response.data as Map<String, dynamic>);
  }

  Future<PayosTopupModel> cancelPayosTopup(String id) async {
    final response = await _api.post(
      '/wallets/me/topups/payos/$id/cancel',
      data: {'cancellation_reason': 'Customer cancelled wallet funding'},
    );
    return PayosTopupModel.fromJson(response.data as Map<String, dynamic>);
  }

  /// GET /wallets/users/{userId} — get wallet + balance.
  Future<WalletModel> getWallet(String userId) async {
    final res = await _api.get(ApiEndpoints.getWallet(userId));
    return WalletModel.fromJson(res.data as Map<String, dynamic>);
  }

  /// POST /wallets/users/{userId} — create wallet (called once after registration).
  Future<WalletModel> createWallet(
    String userId, {
    String currency = 'VND',
  }) async {
    final res = await _api.post(
      ApiEndpoints.createWallet(userId),
      data: {'currency': currency},
    );
    return WalletModel.fromJson(res.data as Map<String, dynamic>);
  }

  /// POST /wallets/users/{userId}/topup — mock top‑up.
  ///
  /// Returns both the updated wallet and the transaction created.
  Future<({WalletModel wallet, WalletTransactionModel transaction})> topUp(
    String userId, {
    required int amount,
    String? description,
    required String idempotencyKey,
  }) async {
    final res = await _api.post(
      ApiEndpoints.topUpWallet(userId),
      data: {
        'amount': amount.toString(),
        if (description != null) 'description': description,
      },
      headers: {'Idempotency-Key': idempotencyKey},
    );
    final data = res.data as Map<String, dynamic>;
    return (
      wallet: WalletModel.fromJson(data['wallet'] as Map<String, dynamic>),
      transaction: WalletTransactionModel.fromJson(
        data['transaction'] as Map<String, dynamic>,
      ),
    );
  }

  /// GET /wallets/{walletId}/transactions — fetch transaction history.
  ///
  /// NOTE: If the backend does not expose this endpoint yet, callers
  /// should handle 404 gracefully. Transaction history is also built
  /// client-side from top-up responses.
  Future<List<WalletTransactionModel>> getTransactions(
    String walletId, {
    int offset = 0,
    int limit = 50,
  }) async {
    final res = await _api.get(
      ApiEndpoints.walletTransactions(walletId),
      queryParameters: {'offset': offset, 'limit': limit},
    );
    final data = res.data;
    // Support both { "items": [...] } and bare [...] formats.
    final List<dynamic> items;
    if (data is Map<String, dynamic> && data.containsKey('items')) {
      items = data['items'] as List<dynamic>;
    } else if (data is List<dynamic>) {
      items = data;
    } else {
      items = [];
    }
    return items
        .map((e) => WalletTransactionModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }
}
