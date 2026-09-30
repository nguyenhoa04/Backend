import 'package:flutter/material.dart';

import 'package:smart_vending_app/features/demo/data/models/demo_cart_item.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_checkout_result.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_order.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_product.dart';
import 'package:smart_vending_app/features/demo/data/models/demo_session.dart';
import 'package:smart_vending_app/features/demo/data/services/demo_api_service.dart';

class DemoProvider extends ChangeNotifier {
  DemoProvider({required DemoApiService service}) : _service = service;

  final DemoApiService _service;

  DemoSession? _session;
  final Map<String, DemoCartItem> _cart = {};
  DemoCheckoutResult? _checkoutResult;
  List<DemoOrder> _orderHistory = [];
  double? _walletBalance;
  bool _isLoading = false;
  bool _hasLoaded = false;
  String? _error;
  String? _infoMessage;
  String _scenarioLabel = 'Manual Demo';

  List<DemoProduct> get catalog => _service.catalog;
  DemoSession? get session => _session;
  DemoCheckoutResult? get checkoutResult => _checkoutResult;
  List<DemoOrder> get orderHistory => _orderHistory;
  double? get walletBalance => _walletBalance;
  bool get isLoading => _isLoading;
  bool get hasLoaded => _hasLoaded;
  String? get error => _error;
  String? get infoMessage => _infoMessage;
  String get scenarioLabel => _scenarioLabel;
  bool get hasActiveSession => _session != null;
  bool get hasCartItems => _cart.isNotEmpty;

  List<DemoCartItem> get cartItems {
    final indexById = {
      for (var i = 0; i < catalog.length; i += 1) catalog[i].id: i,
    };
    final items = _cart.values.toList();
    items.sort((a, b) {
      final left = indexById[a.product.id] ?? 0;
      final right = indexById[b.product.id] ?? 0;
      return left.compareTo(right);
    });
    return items;
  }

  int get cartItemCount =>
      cartItems.fold<int>(0, (sum, item) => sum + item.quantity);

  double get cartTotal =>
      cartItems.fold<double>(0, (sum, item) => sum + item.totalPrice);

  bool get canCheckout => _session != null && _cart.isNotEmpty && !_isLoading;

  List<String> get purchaseApiSteps => [
    'GET /cabinets/code/{cabinet_code}/inventory',
    'POST /sessions/request-unlock',
    'POST /device-events (unlock_sent, door_opened)',
    'POST /device-telemetry/temp-cart (after every TAKE/RETURN)',
    'POST /device-events (door_closed, cart_ready)',
    'POST /sessions/{session_id}/finalize-cart',
    'POST /payments/orders/{order_id}/pay',
    'GET /wallets/users/{user_id}',
    'GET /orders',
  ];

  List<String> get refundApiSteps => [
    'GET /orders',
    'POST /payments/orders/{order_id}/refund',
    'GET /wallets/users/{user_id}',
    'GET /orders',
  ];

  Future<void> bootstrap({required String userId}) async {
    await _run(() async {
      await _service.loadCatalog();
      _walletBalance = await _service.getWalletBalance(userId: userId);
      _orderHistory = await _service.getOrderHistory(userId: userId);
      _hasLoaded = true;
    });
  }

  Future<void> startDemoSession({required String userId}) async {
    await _run(() async {
      _session = await _service.startSession(userId: userId);
      _cart.clear();
      await _service.syncTempCart(session: _session!, items: const []);
      _checkoutResult = null;
      _scenarioLabel = 'Manual Demo';
      _infoMessage =
          'Session started on cabinet ${_session!.cabinetCode}. The app already simulated unlock and door-open events, so you can add items and go to checkout.';
    });
  }

  Future<void> prepareNormalScenario({required String userId}) async {
    await _run(() async {
      _session = await _service.startSession(userId: userId);
      _cart
        ..clear()
        ..['milo'] = DemoCartItem(
          product: _productBySku('milo'),
          quantity: 1,
        )
        ..['th_milk'] = DemoCartItem(
          product: _productBySku('th_milk'),
          quantity: 1,
        );
      await _service.syncTempCart(session: _session!, items: cartItems);
      _checkoutResult = null;
      _scenarioLabel = 'Normal Purchase';
      _infoMessage =
          'Normal purchase loaded. The final cart matches the live cart, so every listed item will be charged when the app sends the real backend checkout flow.';
    });
  }

  Future<void> preparePutBackScenario({required String userId}) async {
    await _run(() async {
      _session = await _service.startSession(userId: userId);
      _cart
        ..clear()
        ..['milo'] = DemoCartItem(
          product: _productBySku('milo'),
          quantity: 1,
        )
        ..['ovaltine'] = DemoCartItem(
          product: _productBySku('ovaltine'),
          quantity: 1,
        )
        ..['vinamilk_chocolate'] = DemoCartItem(
          product: _productBySku('vinamilk_chocolate'),
          quantity: 1,
        );
      await _service.syncTempCart(session: _session!, items: cartItems);
      _checkoutResult = null;
      _scenarioLabel = 'Put-Back Item';
      _infoMessage =
          'Put-back scenario loaded. Tap "Put Back" on Ovaltine before checkout so it is removed from the final cart before the real finalize-cart call.';
    });
  }

  Future<void> addProduct(DemoProduct product) async {
    _error = null;
    final current = _cart[product.id];
    if (current == null) {
      _cart[product.id] = DemoCartItem(product: product, quantity: 1);
    } else {
      _cart[product.id] = current.copyWith(quantity: current.quantity + 1);
    }
    notifyListeners();
    await _syncLiveCart();
  }

  Future<void> increaseQuantity(String productId) async {
    final current = _cart[productId];
    if (current == null) {
      return;
    }
    _cart[productId] = current.copyWith(quantity: current.quantity + 1);
    notifyListeners();
    await _syncLiveCart();
  }

  Future<void> decreaseQuantity(String productId) async {
    final current = _cart[productId];
    if (current == null) {
      return;
    }
    if (current.quantity <= 1) {
      _cart.remove(productId);
    } else {
      _cart[productId] = current.copyWith(quantity: current.quantity - 1);
    }
    notifyListeners();
    await _syncLiveCart();
  }

  Future<void> putBackItem(String productId) async {
    final removed = _cart.remove(productId);
    if (removed == null) {
      return;
    }
    _infoMessage =
        '${removed.product.name} was removed from the final cart. This is a put-back, not a refund.';
    notifyListeners();
    await _syncLiveCart();
  }

  Future<void> clearCart() async {
    _cart.clear();
    _infoMessage = 'Cart cleared.';
    notifyListeners();
    await _syncLiveCart();
  }

  Future<DemoCheckoutResult?> checkout({required String userId}) async {
    DemoCheckoutResult? result;
    await _run(() async {
      if (_session == null) {
        throw StateError('Start a session before checkout.');
      }
      if (_cart.isEmpty) {
        throw StateError('Add at least one item before checkout.');
      }

      final finalized = await _service.finalizeCart(
        session: _session!,
        items: cartItems,
      );
      final paidOrder = await _service.payOrder(orderId: finalized.order.id);
      final completedSession = await _service.getSession(
        sessionId: _session!.id,
      );
      final balance = await _service.getWalletBalance(userId: userId);
      final history = await _service.getOrderHistory(userId: userId);

      result = DemoCheckoutResult(
        session: completedSession,
        chargedItems: finalized.order.items,
        order: paidOrder,
        walletBalanceAfterPayment: balance,
      );
      _session = completedSession;
      _checkoutResult = result;
      _walletBalance = balance;
      _orderHistory = history;
      _infoMessage =
          'Payment completed through the real backend. Only items still present in the final cart were charged.';
    });
    return result;
  }

  Future<void> loadHistory({required String userId}) async {
    await _run(() async {
      _walletBalance = await _service.getWalletBalance(userId: userId);
      _orderHistory = await _service.getOrderHistory(userId: userId);
    });
  }

  Future<void> refundOrder({
    required String userId,
    required String orderId,
  }) async {
    await _run(() async {
      final refunded = await _service.refundOrder(orderId: orderId);
      _walletBalance = await _service.getWalletBalance(userId: userId);
      _orderHistory = await _service.getOrderHistory(userId: userId);
      _checkoutResult = _checkoutResult?.order.id == orderId
          ? DemoCheckoutResult(
              session: _checkoutResult!.session,
              chargedItems: _checkoutResult!.chargedItems,
              order: refunded,
              walletBalanceAfterPayment: _walletBalance ?? 0,
            )
          : _checkoutResult;
      _infoMessage =
          'Refund completed for ${refunded.orderCode}. Refund is only for an already-paid order.';
    });
  }

  void clearFeedback() {
    _error = null;
    _infoMessage = null;
    notifyListeners();
  }

  DemoProduct _productBySku(String sku) {
    return catalog.firstWhere((product) => product.sku == sku);
  }

  Future<void> _syncLiveCart() async {
    final activeSession = _session;
    if (activeSession == null) {
      return;
    }
    try {
      await _service.syncTempCart(session: activeSession, items: cartItems);
    } catch (error) {
      _error = 'Could not sync live cart: $error';
      notifyListeners();
    }
  }

  void reset() {
    _session = null;
    _cart.clear();
    _checkoutResult = null;
    _orderHistory = [];
    _walletBalance = null;
    _isLoading = false;
    _hasLoaded = false;
    _error = null;
    _infoMessage = null;
    _scenarioLabel = 'Manual Demo';
    notifyListeners();
  }

  Future<void> _run(Future<void> Function() action) async {
    _isLoading = true;
    _error = null;
    notifyListeners();
    try {
      await action();
    } on StateError catch (error) {
      _error = error.message;
    } catch (error) {
      _error = 'Demo action failed: $error';
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }
}
