import 'package:smart_vending_app/core/constants/app_constants.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_cart_item.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_order.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_product.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_session.dart';
import 'package:smart_vending_app/features/demo/data/repositories/demo_backend_repository.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/features/orders/data/models/order_item_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';

class DemoApiService {
  DemoApiService({required DemoBackendRepository backend}) : _backend = backend;

  final DemoBackendRepository _backend;

  List<DemoProduct> _catalog = const [];

  List<DemoProduct> get catalog => List.unmodifiable(_catalog);
  String get cabinetCode => AppConstants.demoCabinetCode;
  String get deviceCode => AppConstants.demoDeviceCode;

  Future<void> loadCatalog() async {
    final items = await _backend.getCabinetProducts(cabinetCode);
    _catalog = items
        .where((item) => (item['quantity'] as int? ?? 0) > 0)
        .map(
          (item) => DemoProduct(
            id: item['sku'] as String,
            name: item['product_name'] as String,
            sku: item['sku'] as String,
            price: double.parse(item['unit_price'].toString()),
            unitLabel: 'sản phẩm',
            unitWeightGrams: double.parse(item['unit_weight_grams'].toString()),
          ),
        )
        .toList(growable: false);
  }

  Future<double> getWalletBalance({required String userId}) async {
    final wallet = await _backend.ensureWallet(userId);
    return wallet.balance;
  }

  Future<List<DemoOrder>> getOrderHistory({required String userId}) async {
    final orders = await _backend.listOrders();
    return orders
        .where((order) => order.userId == userId)
        .map(_mapOrder)
        .toList(growable: false);
  }

  Future<DemoSession> startSession({required String userId}) async {
    if (_catalog.isEmpty) {
      await loadCatalog();
    }
    await _backend.ensureWallet(userId);
    final session = await _backend.requestUnlock(cabinetCode);

    await _backend.createDeviceEvent(
      cabinetId: session.cabinetId,
      sessionId: session.id,
      deviceCode: deviceCode,
      deviceKey: AppConstants.demoDeviceKey,
      eventType: 'unlock_sent',
      correlationId: _correlationId(session.id, 'unlock-sent'),
    );
    await _backend.createDeviceEvent(
      cabinetId: session.cabinetId,
      sessionId: session.id,
      deviceCode: deviceCode,
      deviceKey: AppConstants.demoDeviceKey,
      eventType: 'door_opened',
      correlationId: _correlationId(session.id, 'door-opened'),
    );

    final activeSession = await _backend.getSession(session.id);
    return _mapSession(activeSession);
  }

  Future<void> syncTempCart({
    required DemoSession session,
    required List<DemoCartItem> items,
  }) async {
    await _backend.pushTempCart(
      sessionId: session.id,
      deviceCode: deviceCode,
      deviceKey: AppConstants.demoDeviceKey,
      items: items
          .map(
            (item) => {
              'product_id': null,
              'sku': item.product.sku,
              'name': item.product.name,
              'unit_price': item.product.price.round(),
              'unit_weight_grams': item.product.unitWeightGrams,
              'quantity': item.quantity,
            },
          )
          .toList(growable: false),
    );
  }

  Future<({DemoSession session, DemoOrder order})> finalizeCart({
    required DemoSession session,
    required List<DemoCartItem> items,
  }) async {
    await _backend.createDeviceEvent(
      cabinetId: session.cabinetId,
      sessionId: session.id,
      deviceCode: deviceCode,
      deviceKey: AppConstants.demoDeviceKey,
      eventType: 'door_closed',
      correlationId: _correlationId(session.id, 'door-closed'),
    );
    await _backend.createDeviceEvent(
      cabinetId: session.cabinetId,
      sessionId: session.id,
      deviceCode: deviceCode,
      deviceKey: AppConstants.demoDeviceKey,
      eventType: 'cart_ready',
      correlationId: _correlationId(session.id, 'cart-ready'),
    );

    final finalized = await _backend.finalizeCart(
      sessionId: session.id,
      items: items
          .map(
            (item) => {
              'product_id': null,
              'sku': item.product.sku,
              'name': item.product.name,
              'unit_price': item.product.price.toStringAsFixed(2),
              'quantity': item.quantity,
            },
          )
          .toList(growable: false),
      deviceKey: AppConstants.demoDeviceKey,
      idempotencyKey: _idempotencyKey('finalize', session.id),
    );
    return (
      session: _mapSession(finalized.session),
      order: _mapOrder(finalized.order),
    );
  }

  Future<DemoOrder> payOrder({required String orderId}) async {
    final payment = await _backend.payOrder(
      orderId: orderId,
      description: 'Flutter demo wallet payment',
      idempotencyKey: _idempotencyKey('pay', orderId),
    );
    return _mapOrder(payment.order);
  }

  Future<DemoOrder> refundOrder({required String orderId}) async {
    final refund = await _backend.refundOrder(
      orderId: orderId,
      reason: 'Flutter demo refund',
      idempotencyKey: _idempotencyKey('refund', orderId),
    );
    return _mapOrder(refund.order);
  }

  Future<DemoSession> getSession({required String sessionId}) async {
    final session = await _backend.getSession(sessionId);
    return _mapSession(session);
  }

  DemoSession _mapSession(SessionModel session) {
    return DemoSession(
      id: session.id,
      userId: session.userId,
      cabinetId: session.cabinetId,
      cabinetCode: session.cabinetCode ?? cabinetCode,
      status: session.status,
      startedAt: session.createdAt,
    );
  }

  DemoOrder _mapOrder(OrderModel order) {
    return DemoOrder(
      id: order.id,
      orderCode: order.orderCode,
      sessionId: order.sessionId ?? '',
      userId: order.userId,
      items: order.items.map(_mapOrderItem).toList(growable: false),
      totalAmount: order.finalAmount,
      status: order.status,
      paymentStatus: order.paymentStatus,
      refunded: order.paymentStatus == 'refunded' || order.refundedAmount > 0,
      createdAt: order.createdAt,
      updatedAt: order.updatedAt,
    );
  }

  DemoCartItem _mapOrderItem(OrderItemModel item) {
    return DemoCartItem(
      product: DemoProduct(
        id: item.productId ?? item.skuSnapshot,
        name: item.productNameSnapshot,
        sku: item.skuSnapshot,
        price: item.unitPrice,
        unitLabel: 'sản phẩm',
        unitWeightGrams: 0,
      ),
      quantity: item.quantity,
    );
  }

  String _correlationId(String sessionId, String eventType) {
    return '$eventType-$sessionId-${DateTime.now().microsecondsSinceEpoch}';
  }

  String _idempotencyKey(String prefix, String entityId) {
    return '$prefix-$entityId-${DateTime.now().microsecondsSinceEpoch}';
  }
}
