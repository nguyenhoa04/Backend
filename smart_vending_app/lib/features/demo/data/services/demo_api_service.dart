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

  final List<DemoProduct> _catalog = const [
    DemoProduct(
      id: 'coke-zero',
      name: 'Coca-Cola Zero',
      sku: 'SKU-001',
      price: 20000,
      unitLabel: 'Bottle',
    ),
    DemoProduct(
      id: 'sandwich',
      name: 'Chicken Sandwich',
      sku: 'SKU-002',
      price: 30000,
      unitLabel: 'Pack',
    ),
    DemoProduct(
      id: 'chips',
      name: 'Sea Salt Chips',
      sku: 'SKU-003',
      price: 18000,
      unitLabel: 'Bag',
    ),
    DemoProduct(
      id: 'water',
      name: 'Mineral Water',
      sku: 'SKU-004',
      price: 10000,
      unitLabel: 'Bottle',
    ),
  ];

  List<DemoProduct> get catalog => List.unmodifiable(_catalog);
  String get cabinetCode => AppConstants.demoCabinetCode;
  String get deviceCode => AppConstants.demoDeviceCode;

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
    await _backend.ensureWallet(userId);
    final token = await _backend.generateQrToken(
      userId: userId,
      cabinetCode: cabinetCode,
    );
    final session = await _backend.createSessionFromQr(
      token: token.token,
      cabinetCode: cabinetCode,
      deviceKey: AppConstants.demoDeviceKey,
    );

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
        unitLabel: 'Unit',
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
