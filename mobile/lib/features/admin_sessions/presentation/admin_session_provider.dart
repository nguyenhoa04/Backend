import 'package:flutter/foundation.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import '../data/admin_session_repository.dart';

class AdminSessionProvider extends ChangeNotifier {
  AdminSessionProvider({required this.repository});
  final AdminSessionRepository repository;
  List<AdminSession> items = [];
  int total = 0;
  bool loading = false;
  bool submitting = false;
  String? error;
  bool _disposed = false;
  int _generation = 0;
  bool refreshingPending = false;
  final Map<String, Map<String, dynamic>> _unconfirmed = {};
  final Map<String, int> _retryTicks = {};
  final Map<String, int> _retryAttempts = {};
  bool get needsRefresh =>
      items.any((row) => row.pending) || _unconfirmed.isNotEmpty;
  bool isUnconfirmed(String id) => _unconfirmed.containsKey(id);

  bool _transient(AppException error) =>
      error is NetworkException ||
      error is TimeoutException ||
      (error.statusCode ?? 0) >= 500 ||
      error.statusCode == 408 ||
      error.statusCode == 429;

  void _replace(AdminSession updated) {
    items = items.map((row) => row.id == updated.id ? updated : row).toList();
  }

  void _accepted(String id, Map<String, dynamic> response) {
    _unconfirmed.remove(id);
    _retryTicks.remove(id);
    _retryAttempts.remove(id);
    final current = items.where((row) => row.id == id).firstOrNull;
    if (current != null) {
      _replace(
        AdminSession({
          ...current.data,
          'status': response['state'] == 'COMPLETED'
              ? 'cancelled'
              : 'reset_pending',
          'checkout_state': response['state'] == 'COMPLETED'
              ? 'cancelled'
              : 'reset_pending',
          'reset': response,
        }),
      );
    }
  }

  /// Poll each operation by ID; page refreshes must not lose an older session.
  /// An uncertain POST is reconciled with GET before any idempotent retry.
  Future<void> refreshPending() async {
    if (_disposed || loading || submitting || refreshingPending) return;
    final ids = {
      ...items.where((row) => row.pending).map((row) => row.id),
      ..._unconfirmed.keys,
    };
    if (ids.isEmpty) return;
    refreshingPending = true;
    final generation = ++_generation;
    bool failed = false;
    try {
      for (final id in ids) {
        if (_disposed || generation != _generation) return;
        try {
          final updated = await repository.get(id);
          if (_disposed || generation != _generation) return;
          _replace(updated);
          if (updated.pending || updated.resetComplete) {
            _unconfirmed.remove(id);
            _retryTicks.remove(id);
            _retryAttempts.remove(id);
          } else if (_unconfirmed.containsKey(id)) {
            if (updated.financialRecords.isNotEmpty ||
                {'completed', 'cancelled'}.contains(updated.status)) {
              _unconfirmed.remove(id);
              failed = true;
              error =
                  'Phiên đã thay đổi hoặc có chứng từ. Cần kiểm tra lại; hệ thống không tự gửi yêu cầu hủy mới.';
            } else if ((_retryTicks[id] ?? 0) > 0) {
              _retryTicks[id] = _retryTicks[id]! - 1;
            } else {
              final response = await repository.reset(id, _unconfirmed[id]!);
              if (_disposed || generation != _generation) return;
              _accepted(id, response);
            }
          }
        } on AppException catch (e) {
          failed = true;
          if (_disposed || generation != _generation) return;
          error = e.message;
          if (!_transient(e)) {
            _unconfirmed.remove(id);
          } else if (_unconfirmed.containsKey(id)) {
            final attempts = (_retryAttempts[id] ?? 0).clamp(0, 3);
            _retryTicks[id] = 1 << attempts;
            _retryAttempts[id] = attempts + 1;
          }
        }
      }
      if (!failed) error = null;
    } finally {
      refreshingPending = false;
      _notify();
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  Future<void> load({bool more = false, bool silent = false}) async {
    if (loading || refreshingPending || _disposed) return;
    final generation = ++_generation;
    loading = true;
    if (!silent) error = null;
    _notify();
    try {
      final page = await repository.list(offset: more ? items.length : 0);
      if (_disposed || generation != _generation) return;
      final pageIds = page.items.map((row) => row.id).toSet();
      final retained = items.where(
        (row) =>
            !pageIds.contains(row.id) &&
            (row.pending || _unconfirmed.containsKey(row.id)),
      );
      items = more ? [...items, ...page.items] : [...page.items, ...retained];
      total = page.total;
      error = null;
    } on AppException catch (e) {
      if (!_disposed && generation == _generation) error = e.message;
    } finally {
      if (generation == _generation) {
        loading = false;
        _notify();
      }
    }
  }

  Future<Map<String, dynamic>?> reset(
    AdminSession session,
    Map<String, dynamic> confirmation,
  ) async {
    if (submitting || _disposed) return null;
    ++_generation;
    loading = false;
    submitting = true;
    error = null;
    _unconfirmed[session.id] = Map<String, dynamic>.from(confirmation);
    _notify();
    try {
      final response = await repository.reset(session.id, confirmation);
      if (!_disposed) {
        _accepted(session.id, response);
        _notify();
      }
      // No optimistic success: only the Backend's device ACK completes a reset.
      return response;
    } on AppException catch (e) {
      if (!_disposed) error = e.message;
      if (!_transient(e)) _unconfirmed.remove(session.id);
      return null;
    } finally {
      submitting = false;
      _notify();
    }
  }

  Future<void> hardDelete(
    AdminSession session,
    Map<String, dynamic> confirmation,
  ) async {
    if (submitting || _disposed) return;
    ++_generation;
    loading = false;
    submitting = true;
    error = null;
    _notify();
    try {
      await repository.hardDelete(session.id, confirmation);
      await load(silent: true);
    } on AppException catch (e) {
      if (!_disposed) error = e.message;
    } finally {
      submitting = false;
      _notify();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
