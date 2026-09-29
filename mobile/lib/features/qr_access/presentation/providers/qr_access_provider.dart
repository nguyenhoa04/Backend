import 'dart:async';

import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/qr_access/data/models/qr_token_model.dart';
import 'package:smart_vending_app/features/qr_access/data/repositories/qr_access_repository.dart';

/// QR access state management.
///
/// Manages token generation, a 1-second countdown timer that ticks
/// [remainingSeconds] down to zero, and polling for token status
/// changes (e.g. when the cabinet scans the QR code and marks it
/// as "used").
class QrAccessProvider extends ChangeNotifier {
  final QrAccessRepository _repo;

  QrAccessProvider({required QrAccessRepository repo}) : _repo = repo;

  QrTokenModel? _token;
  bool _isLoading = false;
  bool _isRefreshing = false;
  String? _error;
  int _remainingSeconds = 0;

  Timer? _countdownTimer;
  Timer? _pollTimer;
  bool _isPollInFlight = false;

  QrTokenModel? get token => _token;
  bool get isLoading => _isLoading;
  bool get isRefreshing => _isRefreshing;
  String? get error => _error;
  int get remainingSeconds => _remainingSeconds;
  bool get hasToken => _token != null;
  bool get hasError => _error != null;
  bool get hasValidToken =>
      _token != null && _token!.isValid && _remainingSeconds > 0;
  bool get isExpired => _token != null && !hasValidToken && !_token!.isUsed;
  bool get isUsed => _token?.isUsed ?? false;

  Future<void> generateToken({
    required String userId,
    required String cabinetCode,
  }) async {
    _stopTimers();
    _setLoading(true);
    _error = null;

    try {
      _token = await _repo.generateToken(
        userId: userId,
        cabinetCode: cabinetCode,
      );
      _remainingSeconds = _token!.remainingSeconds;
      _startCountdown();
      _startPolling();
    } on AppException catch (e) {
      _error = e.message;
    } finally {
      _setLoading(false);
    }
  }

  Future<void> refreshTokenStatus({bool silent = false}) async {
    if (_token == null) return;

    if (!silent) {
      _setRefreshing(true);
      _error = null;
    }

    try {
      _token = await _repo.getToken(_token!.token);
      _remainingSeconds = _token!.remainingSeconds;

      if (isUsed || isExpired) {
        _stopTimers();
      }
    } on AppException catch (e) {
      if (!silent) {
        _error = e.message;
      }
    } finally {
      if (!silent) {
        _setRefreshing(false);
      } else {
        notifyListeners();
      }
    }
  }

  void _startCountdown() {
    _countdownTimer?.cancel();
    _countdownTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (_remainingSeconds <= 0) {
        _stopTimers();
        notifyListeners();
        return;
      }
      _remainingSeconds--;
      notifyListeners();
    });
  }

  void _startPolling() {
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(const Duration(seconds: 3), (_) async {
      if (_token == null) {
        _stopTimers();
        return;
      }

      // Skip this tick if the previous status check is still in flight.
      if (_isPollInFlight) return;
      _isPollInFlight = true;
      try {
        await refreshTokenStatus(silent: true);
      } finally {
        _isPollInFlight = false;
      }
    });
  }

  void _stopTimers() {
    _countdownTimer?.cancel();
    _countdownTimer = null;
    _pollTimer?.cancel();
    _pollTimer = null;
  }

  /// Stop the countdown and polling timers without dropping the token.
  ///
  /// Called when the QR screen is disposed so no timers keep running
  /// in the background. Use [resumeTimers] when the screen is shown again.
  void pauseTimers() {
    _stopTimers();
  }

  /// Restart the countdown and polling for the current token, if it is
  /// still pending. Remaining time is recomputed from the token's expiry.
  void resumeTimers() {
    final token = _token;
    if (token == null || token.isUsed) return;
    if (_countdownTimer != null || _pollTimer != null) return;

    _remainingSeconds = token.remainingSeconds;
    if (hasValidToken) {
      _startCountdown();
      _startPolling();
    }
    notifyListeners();
  }

  void clear() {
    _stopTimers();
    _token = null;
    _error = null;
    _remainingSeconds = 0;
    _isRefreshing = false;
    notifyListeners();
  }

  void clearError() {
    _error = null;
    notifyListeners();
  }

  @override
  void dispose() {
    _stopTimers();
    super.dispose();
  }

  void _setLoading(bool v) {
    _isLoading = v;
    notifyListeners();
  }

  void _setRefreshing(bool v) {
    _isRefreshing = v;
    notifyListeners();
  }
}
