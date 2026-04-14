import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/features/orders/data/repositories/order_repository.dart';

/// Order state management.
class OrderProvider extends ChangeNotifier {
  final OrderRepository _repo;

  OrderProvider({required OrderRepository repo}) : _repo = repo;

  List<OrderModel> _orders = [];
  OrderModel? _selectedOrder;
  bool _isLoading = false;
  bool _isRefreshing = false;
  bool _hasLoaded = false;
  String? _error;

  List<OrderModel> get orders => _orders;
  OrderModel? get selectedOrder => _selectedOrder;
  bool get isLoading => _isLoading;
  bool get isRefreshing => _isRefreshing;
  bool get hasLoaded => _hasLoaded;
  String? get error => _error;
  bool get hasOrders => _orders.isNotEmpty;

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

  void clearSelection() {
    _selectedOrder = null;
    notifyListeners();
  }

  void clear() {
    _orders = [];
    _selectedOrder = null;
    _isLoading = false;
    _isRefreshing = false;
    _hasLoaded = false;
    _error = null;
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
