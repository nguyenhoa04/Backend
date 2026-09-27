import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/admin_users/data/repositories/admin_user_repository.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';

class AdminUserProvider extends ChangeNotifier {
  AdminUserProvider({required AdminUserRepository repository})
    : _repository = repository;

  final AdminUserRepository _repository;

  List<UserModel> _users = [];
  bool _isLoading = false;
  bool _isSubmitting = false;
  bool _hasLoaded = false;
  int _total = 0;
  String? _error;
  String _search = '';
  String? _roleFilter;
  String? _statusFilter;

  List<UserModel> get users => _users;
  bool get isLoading => _isLoading;
  bool get isSubmitting => _isSubmitting;
  bool get hasLoaded => _hasLoaded;
  int get total => _total;
  String? get error => _error;
  String get search => _search;
  String? get roleFilter => _roleFilter;
  String? get statusFilter => _statusFilter;

  Future<void> initialize() async {
    _search = '';
    _roleFilter = null;
    _statusFilter = null;
    await loadUsers();
  }

  Future<void> loadUsers({bool silent = false}) async {
    if (!silent) {
      _isLoading = true;
      _error = null;
      notifyListeners();
    }
    try {
      final result = await _repository.listUsers(
        search: _search,
        role: _roleFilter,
        status: _statusFilter,
      );
      _users = result.items;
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

  Future<void> applySearch(String value) async {
    _search = value.trim();
    await loadUsers();
  }

  Future<void> applyRole(String? value) async {
    _roleFilter = value;
    await loadUsers();
  }

  Future<void> applyStatus(String? value) async {
    _statusFilter = value;
    await loadUsers();
  }

  UserModel? findUser(String userId) {
    for (final user in _users) {
      if (user.id == userId) return user;
    }
    return null;
  }

  Future<UserModel?> getUser(String userId) async {
    final cached = findUser(userId);
    if (cached != null) return cached;
    _isLoading = true;
    _error = null;
    notifyListeners();
    try {
      return await _repository.getUser(userId);
    } on AppException catch (error) {
      _error = error.message;
      return null;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<UserModel?> createUser(Map<String, dynamic> payload) async {
    return _submit(() => _repository.createUser(payload));
  }

  Future<UserModel?> updateUser(
    String userId,
    Map<String, dynamic> payload,
  ) async {
    return _submit(() => _repository.updateUser(userId, payload));
  }

  Future<UserModel?> setStatus(UserModel user, String status) {
    return updateUser(user.id, {'status': status});
  }

  Future<UserModel?> _submit(Future<UserModel> Function() action) async {
    _isSubmitting = true;
    _error = null;
    notifyListeners();
    try {
      final user = await action();
      await loadUsers(silent: true);
      return user;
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
