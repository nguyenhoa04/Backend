import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';

/// Holds authentication state: current user, loading, error.
///
/// This is a [ChangeNotifier] consumed by Riverpod's
/// `ChangeNotifierProvider`.
class AuthProvider extends ChangeNotifier {
  final AuthRepository _authRepo;
  final TokenStorage _tokenStorage;

  AuthProvider({
    required AuthRepository authRepo,
    required TokenStorage tokenStorage,
  }) : _authRepo = authRepo,
       _tokenStorage = tokenStorage;

  // ── State ────────────────────────────────────────────────────
  UserModel? _user;
  bool _isLoading = false;
  bool _isInitialized = false;
  String? _error;

  UserModel? get user => _user;
  bool get isLoading => _isLoading;
  bool get isLoggedIn => _user != null;
  bool get isInitialized => _isInitialized;
  String? get error => _error;

  // ── Actions ──────────────────────────────────────────────────

  /// Try to restore a previous session from secure storage.
  ///
  /// Returns `true` if a valid user session was restored.
  Future<bool> tryAutoLogin() async {
    final accessToken = await _tokenStorage.getAccessToken();
    if (accessToken == null || accessToken.isEmpty) {
      _isInitialized = true;
      notifyListeners();
      return false;
    }

    _setLoading(true);
    try {
      _user = await _authRepo.getCurrentUser();
      await _tokenStorage.saveUser(_user!);
      _isInitialized = true;
      _setLoading(false);
      return true;
    } on AppException catch (e) {
      // If the stored user ID is invalid, clear it silently and
      // let the user log in again.
      await _tokenStorage.clearAll();
      _error = e.message;
      _isInitialized = true;
      _setLoading(false);
      return false;
    }
  }

  /// Login with email + password.
  ///
  /// Returns `true` on success, `false` on failure (error is in [error]).
  Future<bool> login({required String email, required String password}) async {
    _setLoading(true);
    _error = null;
    try {
      final session = await _authRepo.login(email: email, password: password);
      _user = session.user;
      await _tokenStorage.saveSession(
        accessToken: session.accessToken,
        refreshToken: session.refreshToken,
        user: session.user,
      );
      _setLoading(false);
      return true;
    } on AppException catch (e) {
      _error = e.message;
      _setLoading(false);
      return false;
    }
  }

  /// Register a new account, then persist the user ID for auto-login.
  ///
  /// Returns `true` on success, `false` on failure (error is in [error]).
  Future<bool> register({
    required String email,
    required String fullName,
    required String password,
    String? phoneNumber,
    Map<String, dynamic>? accountConsents,
    Map<String, dynamic>? demoAcknowledgements,
    String? termsVersion,
    String? displayedContentHash,
  }) async {
    _setLoading(true);
    _error = null;
    try {
      final session = await _authRepo.register(
        email: email,
        fullName: fullName,
        password: password,
        phoneNumber: phoneNumber,
        accountConsents: accountConsents,
        demoAcknowledgements: demoAcknowledgements,
        termsVersion: termsVersion,
        displayedContentHash: displayedContentHash,
      );
      _user = session.user;
      await _tokenStorage.saveSession(
        accessToken: session.accessToken,
        refreshToken: session.refreshToken,
        user: session.user,
      );
      _setLoading(false);
      return true;
    } on AppException catch (e) {
      _error = e.message;
      _setLoading(false);
      return false;
    }
  }

  /// Log out: clear stored data and reset state.
  Future<void> logout() async {
    final refreshToken = await _tokenStorage.getRefreshToken();
    if (refreshToken != null && refreshToken.isNotEmpty) {
      try {
        await _authRepo.logout(refreshToken);
      } on AppException {
        // Local logout should still clear app state if backend revoke fails.
      }
    }
    await _tokenStorage.clearAll();
    _user = null;
    _error = null;
    notifyListeners();
  }

  /// Clear local auth state after token refresh fails.
  ///
  /// This does not call the backend logout endpoint because the refresh token
  /// is already invalid or unavailable.
  Future<void> expireLocalSession() async {
    await _tokenStorage.clearAll();
    _user = null;
    _error = 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.';
    _isLoading = false;
    _isInitialized = true;
    notifyListeners();
  }

  /// Refresh the current user profile from the backend.
  Future<void> refreshProfile() async {
    if (_user == null) return;
    _setLoading(true);
    _error = null;
    try {
      _user = await _authRepo.getCurrentUser();
      await _tokenStorage.saveUser(_user!);
    } on AppException catch (e) {
      _error = e.message;
    } finally {
      _setLoading(false);
    }
  }

  void clearError() {
    _error = null;
    notifyListeners();
  }

  void _setLoading(bool v) {
    _isLoading = v;
    notifyListeners();
  }
}
