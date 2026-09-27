import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/admin_products/data/models/admin_product_model.dart';
import 'package:smart_vending_app/features/admin_products/data/repositories/admin_product_repository.dart';

class AdminProductProvider extends ChangeNotifier {
  AdminProductProvider({required AdminProductRepository repository})
    : _repository = repository;

  final AdminProductRepository _repository;

  List<AdminProductModel> _products = [];
  bool _isLoading = false;
  bool _isSubmitting = false;
  bool _hasLoaded = false;
  int _total = 0;
  String? _error;
  String _search = '';
  bool? _activeFilter;

  List<AdminProductModel> get products => _products;
  bool get isLoading => _isLoading;
  bool get isSubmitting => _isSubmitting;
  bool get hasLoaded => _hasLoaded;
  int get total => _total;
  String? get error => _error;
  String get search => _search;
  bool? get activeFilter => _activeFilter;

  Future<void> loadProducts({
    String? search,
    bool? activeFilter,
    bool setFilter = false,
    bool silent = false,
  }) async {
    if (search != null) _search = search.trim();
    if (setFilter) _activeFilter = activeFilter;
    if (!silent) {
      _isLoading = true;
      _error = null;
      notifyListeners();
    }

    try {
      final result = await _repository.listProducts(
        search: _search,
        isActive: _activeFilter,
      );
      _products = result.items;
      _total = result.total;
      _hasLoaded = true;
      _error = null;
    } on AppException catch (error) {
      _error = error.message;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  AdminProductModel? findProduct(String productId) {
    for (final product in _products) {
      if (product.id == productId) return product;
    }
    return null;
  }

  Future<AdminProductModel?> getProduct(String productId) async {
    final cached = findProduct(productId);
    if (cached != null) return cached;
    _isLoading = true;
    _error = null;
    notifyListeners();
    try {
      return await _repository.getProduct(productId);
    } on AppException catch (error) {
      _error = error.message;
      return null;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<AdminProductModel?> createProduct(Map<String, dynamic> payload) async {
    return _submit(() => _repository.createProduct(payload));
  }

  Future<AdminProductModel?> updateProduct(
    String productId,
    Map<String, dynamic> payload,
  ) async {
    return _submit(() => _repository.updateProduct(productId, payload));
  }

  Future<AdminProductModel?> setProductActive(
    AdminProductModel product,
    bool isActive,
  ) async {
    return updateProduct(product.id, {'is_active': isActive});
  }

  Future<AdminProductModel?> _submit(
    Future<AdminProductModel> Function() action,
  ) async {
    _isSubmitting = true;
    _error = null;
    notifyListeners();
    try {
      final product = await action();
      await loadProducts(silent: true);
      return product;
    } on AppException catch (error) {
      _error = error.message;
      return null;
    } finally {
      _isSubmitting = false;
      notifyListeners();
    }
  }

  void clearError() {
    _error = null;
    notifyListeners();
  }
}
