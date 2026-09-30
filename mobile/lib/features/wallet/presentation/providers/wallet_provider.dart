import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';

/// Wallet state management — balance, transactions, loading, error.
class WalletProvider extends ChangeNotifier {
  final WalletRepository _repo;

  WalletProvider({required WalletRepository repo}) : _repo = repo;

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
    if (silent) {
      _isRefreshing = true;
      notifyListeners();
    } else {
      _setLoading(true);
      _error = null;
    }
    try {
      _wallet = await _loadOrCreateWallet(userId);
      // Try loading transactions — fail silently.
      await _loadTransactionsQuietly(_wallet!.id);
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

  /// Create wallet for a user (safe to call even if already exists —
  /// a 409 will be caught and the existing wallet loaded instead).
  Future<void> ensureWallet(String userId) async {
    _setLoading(true);
    _error = null;
    try {
      _wallet = await _createOrGetWallet(userId);
      await _loadTransactionsQuietly(_wallet!.id);
    } on AppException catch (e) {
      _error = e.message;
    } finally {
      _setLoading(false);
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
  Future<bool> topUp(
    String userId,
    double amount, {
    String? description,
  }) async {
    _isTopUpLoading = true;
    _topUpError = null;
    notifyListeners();

    try {
      final result = await _repo.topUp(
        userId,
        amount: amount,
        description: description,
        idempotencyKey: _newIdempotencyKey(userId, 'wallet-topup'),
      );
      _wallet = result.wallet;
      _transactions.insert(0, result.transaction);
      _isTopUpLoading = false;
      notifyListeners();
      return true;
    } on AppException catch (e) {
      _topUpError = e.message;
      _isTopUpLoading = false;
      notifyListeners();
      return false;
    }
  }

  // ── Transactions ─────────────────────────────────────────────

  /// Load transactions from the backend without throwing.
  Future<void> _loadTransactionsQuietly(String walletId) async {
    try {
      final list = await _repo.getTransactions(walletId);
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
    _wallet = null;
    _transactions.clear();
    _error = null;
    _topUpError = null;
    _isRefreshing = false;
    notifyListeners();
  }

  void _setLoading(bool v) {
    _isLoading = v;
    notifyListeners();
  }

  String _newIdempotencyKey(String userId, String action) {
    return '$action-$userId-${DateTime.now().microsecondsSinceEpoch}';
  }
}
