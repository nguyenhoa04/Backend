import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';

/// Order API calls.
class OrderRepository {
  final ApiClient _api;

  OrderRepository({required ApiClient api}) : _api = api;

  /// GET /orders/me — list current user's orders.
  Future<List<OrderModel>> listOrders({int offset = 0, int limit = 50}) async {
    final res = await _api.get(
      ApiEndpoints.listMyOrders,
      queryParameters: {'offset': offset, 'limit': limit},
    );
    final data = res.data as Map<String, dynamic>;
    final items = data['items'] as List<dynamic>;
    return items
        .map((e) => OrderModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /orders/{orderId}
  Future<OrderModel> getOrderById(String orderId) async {
    final res = await _api.get(ApiEndpoints.getOrderById(orderId));
    return OrderModel.fromJson(res.data as Map<String, dynamic>);
  }

  /// GET /orders/by-session/{sessionId}
  Future<OrderModel> getOrderBySession(String sessionId) async {
    final res = await _api.get(ApiEndpoints.getOrderBySession(sessionId));
    return OrderModel.fromJson(res.data as Map<String, dynamic>);
  }

  Future<SessionLifecycleModel> getReceipt(String sessionId) async {
    final response = await _api.get(
      ApiEndpoints.getSessionLifecycle(sessionId),
    );
    return SessionLifecycleModel.fromJson(
      response.data as Map<String, dynamic>,
    );
  }

  /// POST /payments/orders/{orderId}/pay — charge the authenticated user's wallet.
  Future<({OrderModel order, double walletBalanceAfter})> payOrder(
    String orderId, {
    required String idempotencyKey,
  }) async {
    final res = await _api.post(
      ApiEndpoints.payOrder(orderId),
      data: {'description': 'Payment from customer app'},
      headers: {'Idempotency-Key': idempotencyKey},
    );
    final data = res.data as Map<String, dynamic>;
    return (
      order: OrderModel.fromJson(data['order'] as Map<String, dynamic>),
      walletBalanceAfter: double.parse(data['wallet_balance_after'].toString()),
    );
  }
}
