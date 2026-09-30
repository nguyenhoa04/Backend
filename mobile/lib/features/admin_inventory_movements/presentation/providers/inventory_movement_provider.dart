import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/admin_inventory_movements/data/models/inventory_movement_model.dart';
import 'package:smart_vending_app/features/admin_inventory_movements/data/repositories/inventory_movement_repository.dart';

class InventoryMovementProvider extends ChangeNotifier {
  InventoryMovementProvider({required InventoryMovementRepository repository})
    : _repository = repository;

  static const int _pageSize = 50;
  final InventoryMovementRepository _repository;

  List<InventoryMovementModel> _items = [];
  bool _isLoading = false;
  bool _isLoadingMore = false;
  bool _hasLoaded = false;
  int _total = 0;
  int _totalQuantityIn = 0;
  int _totalQuantityOut = 0;
  String? _error;
  String _search = '';
  String? _cabinetId;
  String? _movementType;
  DateTimeRange? _dateRange;

  List<InventoryMovementModel> get items => _items;
  bool get isLoading => _isLoading;
  bool get isLoadingMore => _isLoadingMore;
  bool get hasLoaded => _hasLoaded;
  bool get canLoadMore => _items.length < _total;
  int get total => _total;
  int get totalQuantityIn => _totalQuantityIn;
  int get totalQuantityOut => _totalQuantityOut;
  String? get error => _error;
  String get search => _search;
  String? get cabinetId => _cabinetId;
  String? get movementType => _movementType;
  DateTimeRange? get dateRange => _dateRange;

  Future<void> initialize({String? cabinetId}) async {
    _search = '';
    _cabinetId = cabinetId;
    _movementType = null;
    _dateRange = null;
    await loadMovements(reset: true);
  }

  Future<void> applySearch(String value) async {
    _search = value.trim();
    await loadMovements(reset: true);
  }

  Future<void> applyCabinet(String? cabinetId) async {
    _cabinetId = cabinetId;
    await loadMovements(reset: true);
  }

  Future<void> applyMovementType(String? movementType) async {
    _movementType = movementType;
    await loadMovements(reset: true);
  }

  Future<void> applyDateRange(DateTimeRange? dateRange) async {
    _dateRange = dateRange;
    await loadMovements(reset: true);
  }

  Future<void> loadMovements({bool reset = false}) async {
    if (reset) {
      _isLoading = true;
      _items = [];
    } else {
      if (_isLoadingMore || !canLoadMore) return;
      _isLoadingMore = true;
    }
    _error = null;
    notifyListeners();

    try {
      final range = _dateRange;
      final createdTo = range == null
          ? null
          : DateTime(
              range.end.year,
              range.end.month,
              range.end.day,
              23,
              59,
              59,
              999,
            );
      final result = await _repository.listMovements(
        cabinetId: _cabinetId,
        movementType: _movementType,
        search: _search,
        createdFrom: range?.start,
        createdTo: createdTo,
        offset: reset ? 0 : _items.length,
        limit: _pageSize,
      );
      _items = reset ? result.items : [..._items, ...result.items];
      _total = result.total;
      _totalQuantityIn = result.totalQuantityIn;
      _totalQuantityOut = result.totalQuantityOut;
      _hasLoaded = true;
    } on AppException catch (error) {
      _error = error.message;
    } finally {
      _isLoading = false;
      _isLoadingMore = false;
      notifyListeners();
    }
  }
}
