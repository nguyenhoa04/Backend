import 'package:flutter/foundation.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/wallet/data/models/payos_topup_model.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';

/// Only the backend's verified CREDITED receipt can complete a funding request.
class PayosTopupProvider extends ChangeNotifier {
  final WalletRepository repository;
  final TokenStorage storage;
  String? _userId;
  int _generation = 0;
  bool busy = false;
  String? error;
  PayosTopupModel? current;
  PendingTopUp? pending;

  PayosTopupProvider({
    required this.repository,
    TokenStorage? storage,
    String? userId,
  }) : storage = storage ?? TokenStorage(),
       _userId = userId;

  void bindUser(String? userId) {
    if (_userId == userId) return;
    _generation++;
    _userId = userId;
    busy = false;
    current = null;
    pending = null;
    error = null;
    notifyListeners();
  }

  Future<void> restore(String userId) {
    final generation = _generation;
    return _run(userId, () async {
      final saved = await storage.getPendingPayosTopup(userId);
      if (generation != _generation) return null;
      pending = saved;
      if (saved != null) {
        return repository.createPayosTopup(
          amount: saved.amount,
          description: saved.description,
          idempotencyKey: saved.key,
        );
      }
      return repository.pendingPayosTopup();
    });
  }

  Future<void> create(String userId, int amount, {String? description}) {
    final generation = _generation;
    return _run(userId, () async {
      if (amount < 2000 || amount > 2147483647) {
        throw const ApiException(
          message: 'Số tiền nạp phải từ 2.000 đến 2.147.483.647 đồng.',
          statusCode: 400,
        );
      }
      final saved = await storage.getOrCreatePayosTopup(
        userId,
        amount,
        description,
      );
      if (generation != _generation) return null;
      pending = saved;
      if (pending!.amount != amount || pending!.description != description) {
        throw const ApiException(
          message:
              'Hãy khôi phục hoặc hủy yêu cầu nạp đang chờ trước khi đổi số tiền.',
          statusCode: 409,
        );
      }
      return repository.createPayosTopup(
        amount: amount,
        description: description,
        idempotencyKey: pending!.key,
      );
    });
  }

  Future<void> refresh(String userId) {
    if (_userId != userId) return Future<void>.value();
    if (current == null || current!.status == 'CREATING') {
      return restore(userId);
    }
    return _run(userId, () => repository.refreshPayosTopup(current!.id));
  }

  Future<void> cancel(String userId) => _run(userId, () async {
    if (current == null) return null;
    return repository.cancelPayosTopup(current!.id);
  });

  Future<void> _run(
    String userId,
    Future<PayosTopupModel?> Function() operation,
  ) async {
    if (_userId != userId) return;
    if (busy) return;
    final generation = _generation;
    busy = true;
    error = null;
    notifyListeners();
    try {
      PayosTopupModel? response;
      try {
        response = await operation();
      } on ApiException catch (e) {
        if (e.statusCode != 409) rethrow;
        response = await repository.pendingPayosTopup();
        if (response == null) rethrow;
        if (generation != _generation) return;
        if (pending != null && pending!.key != response.requestKey) {
          await storage.clearPayosTopup(userId, pending!.key);
          pending = null;
        }
      }
      if (generation != _generation) return;
      if (response != null && response.userId != userId) {
        throw StateError('A funding response belongs to another account.');
      }
      current = response;
      if (response == null) return;
      if (response.credited || response.closed) {
        await storage.clearPayosTopup(userId, response.requestKey);
        if (generation == _generation) pending = null;
      } else {
        final saved = PendingTopUp(
          key: response.requestKey,
          amount: response.amount,
          description: response.note,
        );
        await storage.savePendingPayosTopup(userId, saved);
        if (generation == _generation) pending = saved;
      }
    } on AppException catch (e) {
      if (generation == _generation) error = e.message;
    } catch (_) {
      if (generation == _generation) {
        error =
            'Chưa thể xác nhận yêu cầu nạp. Thử lại để kiểm tra cùng giao dịch, tránh nạp trùng.';
      }
    } finally {
      if (generation == _generation) {
        busy = false;
        notifyListeners();
      }
    }
  }

  void newRequest() {
    if (busy || (current != null && !current!.credited && !current!.closed)) {
      return;
    }
    current = null;
    error = null;
    notifyListeners();
  }

  @override
  void dispose() {
    _generation++;
    super.dispose();
  }
}
