import 'package:smart_vending_app/core/constants/app_constants.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';

class DemoBackendRepository {
  DemoBackendRepository({required ApiClient api}) : _api = api;

  final ApiClient _api;

  Future<WalletModel> ensureWallet(String userId) async {
    try {
      return await getWallet(userId);
    } on ApiException catch (error) {
      if (error.statusCode != 404) {
        rethrow;
      }
    }

    final created = await _api.post(
      ApiEndpoints.createWallet(userId),
      data: {'currency': AppConstants.currency},
    );
    return WalletModel.fromJson(created.data as Map<String, dynamic>);
  }

  Future<WalletModel> getWallet(String userId) async {
    final response = await _api.get(ApiEndpoints.getWallet(userId));
    return WalletModel.fromJson(response.data as Map<String, dynamic>);
  }

  Future<List<OrderModel>> listOrders({int offset = 0, int limit = 50}) async {
    final response = await _api.get(
      ApiEndpoints.listMyOrders,
      queryParameters: {'offset': offset, 'limit': limit},
    );
    final data = response.data as Map<String, dynamic>;
    final items = data['items'] as List<dynamic>;
    return items
        .map((item) => OrderModel.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<List<Map<String, dynamic>>> getCabinetProducts(
    String cabinetCode,
  ) async {
    final response = await _api.get(
      ApiEndpoints.getCabinetInventoryByCode(cabinetCode),
    );
    final data = response.data as Map<String, dynamic>;
    return (data['items'] as List<dynamic>? ?? [])
        .map((item) => item as Map<String, dynamic>)
        .toList(growable: false);
  }

  Future<SessionModel> requestUnlock(String cabinetCode) async {
    final response = await _api.post(
      ApiEndpoints.requestUnlock,
      data: {'cabinet_code': cabinetCode},
    );
    final data = response.data as Map<String, dynamic>;
    final sessionId = data['session_id'] as String;
    final sessionResponse = await _api.get(
      ApiEndpoints.getSessionById(sessionId),
    );
    return SessionModel.fromJson(sessionResponse.data as Map<String, dynamic>);
  }

  Future<void> createDeviceEvent({
    required String cabinetId,
    required String sessionId,
    required String deviceCode,
    required String deviceKey,
    required String eventType,
    required String correlationId,
  }) async {
    await _api.post(
      ApiEndpoints.createDeviceEvent,
      data: {
        'cabinet_id': cabinetId,
        'session_id': sessionId,
        'device_type': AppConstants.demoDeviceType,
        'device_code': deviceCode,
        'event_type': eventType,
        'correlation_id': correlationId,
      },
      headers: _deviceHeaders(deviceKey, deviceCode: deviceCode),
    );
  }

  Future<void> pushTempCart({
    required String sessionId,
    required String deviceCode,
    required String deviceKey,
    required List<Map<String, dynamic>> items,
  }) async {
    await _api.post(
      ApiEndpoints.pushSessionTempCart,
      data: {
        'session_id': sessionId,
        'snapshot_version': 'flutter-${DateTime.now().microsecondsSinceEpoch}',
        'total_quantity': items.fold<int>(
          0,
          (total, item) => total + (item['quantity'] as int),
        ),
        'items': items,
      },
      headers: _deviceHeaders(deviceKey, deviceCode: deviceCode),
    );
  }

  Future<({SessionModel session, OrderModel order})> finalizeCart({
    required String sessionId,
    required List<Map<String, dynamic>> items,
    required String deviceKey,
    String? idempotencyKey,
  }) async {
    final response = await _api.post(
      ApiEndpoints.finalizeCart(sessionId),
      data: {
        'source': 'flutter_demo',
        'confidence': 0.99,
        'note': 'Final cart from Flutter graduation demo',
        'items': items,
      },
      headers: _deviceHeaders(
        deviceKey,
        deviceCode: AppConstants.demoDeviceCode,
        idempotencyKey: idempotencyKey,
      ),
    );
    final data = response.data as Map<String, dynamic>;
    return (
      session: SessionModel.fromJson(data['session'] as Map<String, dynamic>),
      order: OrderModel.fromJson(data['order'] as Map<String, dynamic>),
    );
  }

  Future<
    ({
      OrderModel order,
      WalletTransactionModel transaction,
      double walletBalanceAfter,
    })
  >
  payOrder({
    required String orderId,
    String? description,
    String? idempotencyKey,
  }) async {
    final response = await _api.post(
      ApiEndpoints.payOrder(orderId),
      data: {if (description != null) 'description': description},
      headers: idempotencyKey == null
          ? null
          : {'Idempotency-Key': idempotencyKey},
    );
    final data = response.data as Map<String, dynamic>;
    return (
      order: OrderModel.fromJson(data['order'] as Map<String, dynamic>),
      transaction: WalletTransactionModel.fromJson(
        data['transaction'] as Map<String, dynamic>,
      ),
      walletBalanceAfter: double.parse(data['wallet_balance_after'].toString()),
    );
  }

  Future<
    ({
      OrderModel order,
      WalletTransactionModel transaction,
      double walletBalanceAfter,
    })
  >
  refundOrder({
    required String orderId,
    String? reason,
    String? idempotencyKey,
  }) async {
    final response = await _api.post(
      ApiEndpoints.refundOrder(orderId),
      data: {if (reason != null) 'reason': reason},
      headers: idempotencyKey == null
          ? null
          : {'Idempotency-Key': idempotencyKey},
    );
    final data = response.data as Map<String, dynamic>;
    return (
      order: OrderModel.fromJson(data['order'] as Map<String, dynamic>),
      transaction: WalletTransactionModel.fromJson(
        data['transaction'] as Map<String, dynamic>,
      ),
      walletBalanceAfter: double.parse(data['wallet_balance_after'].toString()),
    );
  }

  Future<SessionModel> getSession(String sessionId) async {
    final response = await _api.get(ApiEndpoints.getSessionById(sessionId));
    return SessionModel.fromJson(response.data as Map<String, dynamic>);
  }

  Map<String, dynamic> _deviceHeaders(
    String deviceKey, {
    String? deviceCode,
    String? idempotencyKey,
  }) {
    return {
      'X-Device-Key': deviceKey,
      if (deviceCode != null) 'X-Device-Code': deviceCode,
      if (idempotencyKey != null) 'Idempotency-Key': idempotencyKey,
    };
  }
}
