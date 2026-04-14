import 'package:flutter/foundation.dart';

import '../constants/app_constants.dart';
import '../storage/backend_config_storage.dart';

/// Holds the currently selected backend URL and persists updates.
class BackendConfigController extends ChangeNotifier {
  final BackendConfigStorage _storage;

  BackendConfigController({required BackendConfigStorage storage})
    : _storage = storage {
    _load();
  }

  String _baseUrl = AppConstants.baseUrl;
  bool _isLoading = true;
  bool _isSaving = false;
  String? _error;

  String get baseUrl => _baseUrl;
  bool get isLoading => _isLoading;
  bool get isSaving => _isSaving;
  String? get error => _error;

  Future<void> _load() async {
    try {
      _baseUrl = await _storage.getBaseUrl();
      _error = null;
    } catch (_) {
      _error = 'Could not load backend settings.';
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<bool> saveBaseUrl(String rawBaseUrl) async {
    final normalized = BackendConfigStorage.normalizeBaseUrl(rawBaseUrl);
    if (normalized == null) {
      _error = 'Enter a valid URL like http://192.168.11.181:8000';
      notifyListeners();
      return false;
    }

    _isSaving = true;
    _error = null;
    notifyListeners();

    try {
      await _storage.saveBaseUrl(normalized);
      _baseUrl = normalized;
      return true;
    } catch (_) {
      _error = 'Could not save backend settings.';
      return false;
    } finally {
      _isSaving = false;
      notifyListeners();
    }
  }

  Future<void> resetToDefault() async {
    await saveBaseUrl(AppConstants.baseUrl);
  }

  void clearError() {
    _error = null;
    notifyListeners();
  }
}
