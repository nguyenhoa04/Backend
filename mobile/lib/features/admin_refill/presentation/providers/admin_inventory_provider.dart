import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/admin_cabinet_model.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/cabinet_inventory_model.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/cabinet_refill_log_model.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/cabinet_refill_response_model.dart';
import 'package:smart_vending_app/features/admin_refill/data/repositories/admin_inventory_repository.dart';

class AdminInventoryProvider extends ChangeNotifier {
  final AdminInventoryRepository _repo;

  AdminInventoryProvider({required AdminInventoryRepository repo})
    : _repo = repo;

  List<AdminCabinetModel> _cabinets = [];
  CabinetInventoryModel? _selectedInventory;
  List<CabinetRefillLogModel> _refillLogs = [];
  String? _refillLogsCabinetId;
  bool _isCabinetsLoading = false;
  bool _isInventoryLoading = false;
  bool _isLogsLoading = false;
  bool _isSubmitting = false;
  bool _hasLoadedCabinets = false;
  bool _hasLoadedInventory = false;
  bool _hasLoadedLogs = false;
  String? _error;
  String? _successMessage;

  List<AdminCabinetModel> get cabinets => _cabinets;
  CabinetInventoryModel? get selectedInventory => _selectedInventory;
  List<CabinetRefillLogModel> get refillLogs => _refillLogs;
  String? get refillLogsCabinetId => _refillLogsCabinetId;
  bool get isCabinetsLoading => _isCabinetsLoading;
  bool get isInventoryLoading => _isInventoryLoading;
  bool get isLogsLoading => _isLogsLoading;
  bool get isSubmitting => _isSubmitting;
  bool get hasLoadedCabinets => _hasLoadedCabinets;
  bool get hasLoadedInventory => _hasLoadedInventory;
  bool get hasLoadedLogs => _hasLoadedLogs;
  String? get error => _error;
  String? get successMessage => _successMessage;

  Future<void> loadCabinets({bool refresh = false}) async {
    if (refresh) {
      _error = null;
      _successMessage = null;
    } else {
      _isCabinetsLoading = true;
      _error = null;
      notifyListeners();
    }

    try {
      _cabinets = await _repo.listCabinets();
      _hasLoadedCabinets = true;
    } on AppException catch (e) {
      _error = e.message;
    } finally {
      _isCabinetsLoading = false;
      notifyListeners();
    }
  }

  Future<void> loadCabinetInventory(
    String cabinetId, {
    bool silent = false,
  }) async {
    if (!silent) {
      _isInventoryLoading = true;
      _error = null;
      notifyListeners();
    }

    try {
      _selectedInventory = await _repo.getCabinetInventory(cabinetId);
      _hasLoadedInventory = true;
    } on AppException catch (e) {
      _error = e.message;
    } finally {
      _isInventoryLoading = false;
      notifyListeners();
    }
  }

  Future<void> loadRefillLogs(String cabinetId, {bool silent = false}) async {
    if (!silent) {
      _isLogsLoading = true;
      _error = null;
      notifyListeners();
    }

    try {
      _refillLogs = await _repo.getCabinetRefillLogs(cabinetId);
      _refillLogsCabinetId = cabinetId;
      _hasLoadedLogs = true;
    } on AppException catch (e) {
      _error = e.message;
    } finally {
      _isLogsLoading = false;
      notifyListeners();
    }
  }

  Future<CabinetRefillResponseModel?> submitRefill({
    required String cabinetId,
    required List<Map<String, dynamic>> items,
    String? note,
  }) async {
    _isSubmitting = true;
    _error = null;
    _successMessage = null;
    notifyListeners();

    try {
      final result = await _repo.refillCabinet(
        cabinetId: cabinetId,
        items: items,
        note: note,
      );
      _successMessage = result.message;
      await loadCabinetInventory(cabinetId, silent: true);
      await loadRefillLogs(cabinetId, silent: true);
      return result;
    } on AppException catch (e) {
      _error = e.message;
      return null;
    } finally {
      _isSubmitting = false;
      notifyListeners();
    }
  }

  void clearMessages() {
    _error = null;
    _successMessage = null;
    notifyListeners();
  }

  void clearSelection() {
    _selectedInventory = null;
    _refillLogs = [];
    _refillLogsCabinetId = null;
    _hasLoadedInventory = false;
    _hasLoadedLogs = false;
    _error = null;
    _successMessage = null;
    notifyListeners();
  }
}
