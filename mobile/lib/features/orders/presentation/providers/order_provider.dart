import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/features/orders/data/repositories/order_repository.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';

/// Order state management.
class OrderProvider extends ChangeNotifier {
  final OrderRepository _repo;
  final TokenStorage _paymentStorage;

  OrderProvider({required OrderRepository repo, TokenStorage? paymentStorage})
    : _repo = repo,
      _paymentStorage = paymentStorage ?? TokenStorage();

  List<OrderModel> _orders = [];
  OrderModel? _selectedOrder;
  bool _isLoading = false;
  bool _isRefreshing = false;
  bool _hasLoaded = false;
  bool _isPaying = false;
  String? _error;
  String? _paymentError;

  /// Session ID → order cache. Populated by [loadOrderBySession].
  final Map<String, OrderModel> _sessionOrderCache = {};

  List<OrderModel> get orders => _orders;
  OrderModel? get selectedOrder => _selectedOrder;
  bool get isLoading => _isLoading;
  bool get isRefreshing => _isRefreshing;
  bool get hasLoaded => _hasLoaded;
  bool get isPaying => _isPaying;
  String? get error => _error;
  String? get paymentError => _paymentError;
  bool get hasOrders => _orders.isNotEmpty;

  /// Return the cached order for a given session, or null if not yet loaded.
  OrderModel? orderForSession(String sessionId) =>
      _sessionOrderCache[sessionId];

  Future<void> loadOrders({String? userId, bool silent = false}) async {
    if (silent) {
      _isRefreshing = true;
      notifyListeners();
    } else {
      _setLoading(true);
      _error = null;
    }

    try {
      final all = await _repo.listOrders();
      _orders = userId != null
          ? all.where((o) => o.userId == userId).toList()
          : all;
      _orders.sort((a, b) => b.createdAt.compareTo(a.createdAt));
      _syncSelectedOrder();
      _hasLoaded = true;
    } on AppException catch (e) {
      if (!silent) {
        _error = e.message;
      }
    } finally {
      if (silent) {
        _isRefreshing = false;
        notifyListeners();
      } else {
        _setLoading(false);
      }
    }
  }

  Future<void> loadOrder(String orderId, {bool silent = false}) async {
    if (silent) {
      _isRefreshing = true;
      notifyListeners();
    } else {
      _setLoading(true);
      _error = null;
    }

    try {
      final order = await _repo.getOrderById(orderId);
      _upsertOrder(order);
      _selectedOrder = order;
      _hasLoaded = true;
    } on AppException catch (e) {
      if (!silent) {
        _error = e.message;
      }
    } finally {
      if (silent) {
        _isRefreshing = false;
        notifyListeners();
      } else {
        _setLoading(false);
      }
    }
  }

  void selectOrder(OrderModel order) {
    _selectedOrder = order;
    notifyListeners();
  }

  Future<void> refreshOrders({String? userId}) async {
    await loadOrders(userId: userId, silent: true);
  }

  Future<void> refreshOrder(String orderId) async {
    await loadOrder(orderId, silent: true);
  }

  /// Silently fetch the order linked to [sessionId] and cache it.
  ///
  /// Returns `true` if an order was found, `false` on 404/error.
  /// Calling this repeatedly is safe — it just refreshes the cache.
  Future<bool> loadOrderBySession(String sessionId) async {
    try {
      final order = await _repo.getOrderBySession(sessionId);
      _sessionOrderCache[sessionId] = order;
      _upsertOrder(order);
      notifyListeners();
      return true;
    } on AppException {
      // 404 = order not yet created (session still being processed). Ignore.
      return false;
    }
  }

  Future<bool> payOrder(String orderId) async {
    if (_isPaying) return false;
    _isPaying = true;
    _paymentError = null;
    notifyListeners();
    try {
      final key = await _paymentStorage.getOrCreatePaymentKey(orderId);
      final result = await _repo.payOrder(orderId, idempotencyKey: key);
      await _clearPaymentKey(orderId);
      _upsertOrder(result.order);
      _selectedOrder = result.order;
      return true;
    } on AppException catch (e) {
      // A recorded business rejection ends this attempt. Timeouts, network
      // errors, server errors and in-flight conflicts reuse the durable key.
      if ({400, 404, 422}.contains(e.statusCode) ||
          (e.statusCode == 409 && e.errorCode != 'REQUEST_IN_PROGRESS')) {
        await _clearPaymentKey(orderId);
      }
      _paymentError = e.message;
      return false;
    } catch (_) {
      _paymentError = 'Không thể xác nhận thanh toán. Vui lòng thử lại.';
      return false;
    } finally {
      _isPaying = false;
      notifyListeners();
    }
  }

  Future<void> _clearPaymentKey(String orderId) async {
    try {
      await _paymentStorage.clearPaymentKey(orderId);
    } catch (_) {
      // The Backend result remains authoritative if local cleanup fails.
      // Keeping a key can only replay its recorded result, never debit twice.
      debugPrint('Pending payment key cleanup deferred');
    }
  }

  void clearPaymentError() {
    _paymentError = null;
    notifyListeners();
  }

  void clearSelection() {
    _selectedOrder = null;
    notifyListeners();
  }

  void clear() {
    _orders = [];
    _selectedOrder = null;
    _sessionOrderCache.clear();
    _isLoading = false;
    _isRefreshing = false;
    _hasLoaded = false;
    _isPaying = false;
    _error = null;
    _paymentError = null;
    notifyListeners();
  }

  void _syncSelectedOrder() {
    if (_selectedOrder == null) {
      return;
    }

    final index = _orders.indexWhere((order) => order.id == _selectedOrder!.id);
    if (index >= 0) {
      _selectedOrder = _orders[index];
    }
  }

  void _upsertOrder(OrderModel order) {
    final index = _orders.indexWhere((item) => item.id == order.id);
    if (index >= 0) {
      _orders[index] = order;
    } else {
      _orders.insert(0, order);
    }

    _orders.sort((a, b) => b.createdAt.compareTo(a.createdAt));
  }

  void _setLoading(bool v) {
    _isLoading = v;
    notifyListeners();
  }
}
