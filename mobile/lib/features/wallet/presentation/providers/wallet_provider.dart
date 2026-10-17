import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';

/// Wallet state management — balance, transactions, loading, error.
class WalletProvider extends ChangeNotifier {
  final WalletRepository _repo;
  final TokenStorage _topupStorage;
  PendingTopUp? _pendingTopup;
  int? lastTopupDebtApplied;
  int? lastTopupWalletBalance;
  String? lastTopupId;
  int _generation = 0;

  PendingTopUp? get pendingTopup => _pendingTopup;

  WalletProvider({required WalletRepository repo, TokenStorage? topupStorage})
    : _repo = repo,
      _topupStorage = topupStorage ?? TokenStorage();

  // ── State ────────────────────────────────────────────────────
  WalletModel? _wallet;
  final List<WalletTransactionModel> _transactions = [];
  bool _isLoading = false;
  bool _isRefreshing = false;
  bool _isTopUpLoading = false;
  String? _error;
  String? _topUpError;

  WalletModel? get wallet => _wallet;
  List<WalletTransactionModel> get transactions =>
      List.unmodifiable(_transactions);
  bool get isLoading => _isLoading;
  bool get isRefreshing => _isRefreshing;
  bool get isTopUpLoading => _isTopUpLoading;
  String? get error => _error;
  String? get topUpError => _topUpError;

  // ── Wallet ───────────────────────────────────────────────────

  /// Fetch the wallet for the authenticated user.
  ///
  /// Also tries to load transaction history from the backend; if
  /// the endpoint returns an error the local list is kept as-is.
  Future<void> loadWallet(String userId, {bool silent = false}) async {
    final generation = _generation;
    if (silent) {
      _isRefreshing = true;
      notifyListeners();
    } else {
      _setLoading(true);
      _error = null;
    }
    try {
      final wallet = await _loadOrCreateWallet(userId);
      if (generation != _generation) return;
      _wallet = wallet;
      // Try loading transactions — fail silently.
      await _loadTransactionsQuietly(_wallet!.id);
    } on AppException catch (e) {
      if (generation != _generation) return;
      if (!silent) {
        _error = e.message;
      }
    } finally {
      if (generation != _generation) {
        // Ignore responses belonging to a signed-out account.
      } else if (silent) {
        _isRefreshing = false;
        notifyListeners();
      } else {
        _setLoading(false);
      }
    }
  }

  /// Create wallet for a user (safe to call even if already exists —
  /// a 409 will be caught and the existing wallet loaded instead).
  Future<void> ensureWallet(String userId) async {
    final generation = _generation;
    _setLoading(true);
    _error = null;
    try {
      final wallet = await _createOrGetWallet(userId);
      if (generation != _generation) return;
      _wallet = wallet;
      await _loadTransactionsQuietly(_wallet!.id);
    } on AppException catch (e) {
      if (generation == _generation) _error = e.message;
    } finally {
      if (generation == _generation) _setLoading(false);
    }
  }

  Future<WalletModel> _loadOrCreateWallet(String userId) async {
    try {
      return await _repo.getWallet(userId);
    } on ApiException catch (e) {
      // New accounts may not have a wallet yet. Create one transparently.
      if (e.statusCode == 404) {
        return _createOrGetWallet(userId);
      }
      rethrow;
    }
  }

  Future<WalletModel> _createOrGetWallet(String userId) async {
    try {
      return await _repo.createWallet(userId);
    } on ApiException catch (e) {
      // Another request may have created the wallet already.
      if (e.statusCode == 409) {
        return _repo.getWallet(userId);
      }
      rethrow;
    }
  }

  // ── Top-up ───────────────────────────────────────────────────

  /// Execute a mock top‑up.
  ///
  /// Returns `true` on success, `false` on failure.
  Future<void> restorePendingTopup(String userId) async {
    final generation = _generation;
    try {
      final pending = await _topupStorage.getPendingTopup(userId);
      if (generation != _generation) return;
      _pendingTopup = pending;
    } catch (_) {
      _topUpError =
          'Không thể đọc yêu cầu nạp tiền đang chờ. Vui lòng thử lại.';
    }
    if (generation == _generation) notifyListeners();
  }

  Future<bool> topUp(String userId, int amount, {String? description}) async {
    if (_isTopUpLoading) return false;
    if (amount <= 0 || amount > 9999999999) {
      _topUpError = 'Số tiền phải là số nguyên VND từ 1 đến 9.999.999.999.';
      notifyListeners();
      return false;
    }
    final generation = _generation;
    _isTopUpLoading = true;
    _topUpError = null;
    notifyListeners();
    PendingTopUp? attempt;
    try {
      attempt = await _topupStorage.getOrCreateTopup(
        userId,
        amount,
        description,
      );
      if (generation != _generation) return false;
      _pendingTopup = attempt;
      if (attempt.amount != amount || attempt.description != description) {
        _topUpError =
            'Có yêu cầu nạp tiền chưa được xác nhận. Hãy thử lại yêu cầu cũ trước khi đổi số tiền.';
        return false;
      }
      final result = await _repo.topUp(
        userId,
        amount: attempt.amount,
        description: attempt.description,
        idempotencyKey: attempt.key,
      );
      // Persisted retries recover exactly this Backend transaction after a crash.
      try {
        await _topupStorage.clearTopup(userId, attempt.key);
      } catch (_) {
        // Retaining the original key can only replay the same credit.
      }
      if (generation != _generation) return false;
      _pendingTopup = null;
      _wallet = result.wallet;
      _transactions.removeWhere((tx) => tx.id == result.transaction.id);
      _transactions.insert(0, result.transaction);
      lastTopupId = result.transaction.id;
      lastTopupWalletBalance = result.wallet.balanceVnd;
      final grossAfter = result.transaction.balanceAfterVnd;
      final netAfter = result.wallet.balanceVnd;
      final credited = result.transaction.amountVnd;
      // Both values belong to the same committed top-up response. Never compare
      // a current wallet against an older replay or use floating point here.
      lastTopupDebtApplied =
          grossAfter != null &&
              netAfter != null &&
              credited != null &&
              grossAfter >= netAfter &&
              grossAfter - netAfter <= credited
          ? grossAfter - netAfter
          : null;
      return true;
    } on AppException catch (error) {
      if (generation != _generation) return false;
      // Only definitive request rejections end an attempt. Uncertain conflicts,
      // server errors and lost responses retain the payload and key for retry.
      if ({400, 404, 422}.contains(error.statusCode) && attempt != null) {
        try {
          await _topupStorage.clearTopup(userId, attempt.key);
          _pendingTopup = null;
        } catch (_) {
          /* Retry retains the durable request. */
        }
      }
      _topUpError = error.message;
      return false;
    } catch (_) {
      if (generation == _generation) {
        _topUpError =
            'Chưa thể xác nhận nạp tiền. Thử lại để kiểm tra cùng yêu cầu, không nạp trùng.';
      }
      return false;
    } finally {
      if (generation == _generation) {
        _isTopUpLoading = false;
        notifyListeners();
      }
    }
  }

  // ── Transactions ─────────────────────────────────────────────

  /// Load transactions from the backend without throwing.
  Future<void> _loadTransactionsQuietly(String walletId) async {
    final generation = _generation;
    try {
      final list = await _repo.getTransactions(walletId);
      if (generation != _generation) return;
      _transactions
        ..clear()
        ..addAll(list);
    } on AppException {
      // Endpoint may not exist yet — keep local list.
    }
  }

  /// Reload just transactions (e.g. after coming back from top-up).
  Future<void> refreshTransactions() async {
    if (_wallet == null) return;
    await _loadTransactionsQuietly(_wallet!.id);
    notifyListeners();
  }

  // ── Helpers ──────────────────────────────────────────────────

  void clearError() {
    _error = null;
    _topUpError = null;
    notifyListeners();
  }

  /// Reset everything (e.g. on logout).
  void reset() {
    _generation++;
    _isTopUpLoading = false;
    _pendingTopup = null;
    lastTopupId = null;
    lastTopupDebtApplied = null;
    lastTopupWalletBalance = null;
    _wallet = null;
    _transactions.clear();
    _error = null;
    _topUpError = null;
    _isRefreshing = false;
    _isLoading = false;
    notifyListeners();
  }

  @override
  void dispose() {
    _generation++;
    super.dispose();
  }

  void _setLoading(bool v) {
    _isLoading = v;
    notifyListeners();
  }
}
