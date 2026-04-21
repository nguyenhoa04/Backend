import 'package:flutter/material.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';

import '../../data/models/registration_qr_validation_model.dart';
import '../../data/models/scanned_qr_content.dart';
import '../../data/repositories/registration_qr_repository.dart';
import '../../utils/qr_parser.dart';

/// Ephemeral state for the QR scanning flow.
///
/// Life-cycle: created globally in `providers.dart`, cleared when the user
/// leaves the scan flow or logs out.
class QrScanProvider extends ChangeNotifier {
  final RegistrationQrRepository _registrationRepo;

  QrScanProvider({required RegistrationQrRepository registrationRepo})
    : _registrationRepo = registrationRepo;

  ScannedQrContent? _lastScan;
  RegistrationQrValidationModel? _registrationValidation;
  bool _isProcessing = false;
  String? _error;

  // ── Public state ────────────────────────────────────────────────

  /// The most recently parsed QR content (null before first scan).
  ScannedQrContent? get lastScan => _lastScan;

  RegistrationQrValidationModel? get registrationValidation =>
      _registrationValidation;

  /// `true` while the app is doing post-scan work (e.g. calling backend).
  bool get isProcessing => _isProcessing;

  /// Non-null error string set when post-scan actions fail.
  String? get error => _error;

  bool get hasResult => _lastScan != null;
  bool get hasError => _error != null;

  // ── Actions ─────────────────────────────────────────────────────

  /// Parse [rawValue] and store the result.
  ///
  /// Returns the parsed [ScannedQrContent] so the caller (scanner screen)
  /// can decide immediately whether to navigate.
  ScannedQrContent handleScan(String rawValue) {
    _lastScan = QrParser.parse(rawValue);
    _registrationValidation = null;
    _error = null;
    notifyListeners();
    return _lastScan!;
  }

  Future<RegistrationQrValidationModel?> validateRegistrationQr() async {
    final content = _lastScan;
    if (content == null || !content.isRegister) {
      setError('This QR code is not a registration QR.');
      return null;
    }

    if (content.registrationToken == null ||
        content.registrationToken!.isEmpty) {
      setError('Registration QR is missing the backend validation token.');
      return null;
    }

    _isProcessing = true;
    _error = null;
    notifyListeners();

    try {
      final result = await _registrationRepo.validateRegistrationQr(
        token: content.registrationToken!,
        cabinetCode: content.cabinetRef,
      );
      _registrationValidation = result;
      return result;
    } on AppException catch (error) {
      _error = error.message;
      return null;
    } finally {
      _isProcessing = false;
      notifyListeners();
    }
  }

  /// Set processing state (e.g. while calling backend after scan).
  void setProcessing(bool value) {
    _isProcessing = value;
    notifyListeners();
  }

  /// Set an error message (e.g. backend call failed).
  void setError(String message) {
    _error = message;
    _isProcessing = false;
    notifyListeners();
  }

  /// Reset all scan state.
  void clear() {
    _lastScan = null;
    _registrationValidation = null;
    _isProcessing = false;
    _error = null;
    notifyListeners();
  }

  void clearError() {
    _error = null;
    notifyListeners();
  }
}
