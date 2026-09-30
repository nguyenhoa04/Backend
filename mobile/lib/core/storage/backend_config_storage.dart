import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../constants/app_constants.dart';

/// Persists the backend base URL used by the mobile app.
class BackendConfigStorage {
  static const _storage = FlutterSecureStorage();
  static const _keyBaseUrl = 'backend_base_url';
  static final File _fallbackFile = File(
    '${Directory.systemTemp.path}/smart_vending_backend_url.txt',
  );

  Future<String> getBaseUrl() async {
    try {
      final value = await _storage.read(key: _keyBaseUrl);
      final normalized = normalizeBaseUrl(value);
      if (normalized != null) {
        return normalized;
      }
    } catch (_) {
      // Fall through to the temp-file fallback below.
    }

    if (await _fallbackFile.exists()) {
      final value = await _fallbackFile.readAsString();
      final normalized = normalizeBaseUrl(value);
      if (normalized != null) {
        return normalized;
      }
    }

    return AppConstants.baseUrl;
  }

  Future<void> saveBaseUrl(String baseUrl) async {
    final normalized = normalizeBaseUrl(baseUrl) ?? AppConstants.baseUrl;
    try {
      await _storage.write(key: _keyBaseUrl, value: normalized);
    } catch (_) {
      await _fallbackFile.writeAsString(normalized, flush: true);
    }
  }

  static String apiBaseUrl(String baseUrl) {
    final normalized = normalizeBaseUrl(baseUrl) ?? AppConstants.baseUrl;
    final apiPrefix = AppConstants.apiPrefix.trim();
    if (apiPrefix.isEmpty || normalized.endsWith(apiPrefix)) {
      return normalized;
    }
    return '$normalized$apiPrefix';
  }

  static String? normalizeBaseUrl(String? raw) {
    if (raw == null) return null;

    final trimmed = raw.trim();
    if (trimmed.isEmpty) return null;

    final withScheme = trimmed.contains('://') ? trimmed : 'http://$trimmed';
    final uri = Uri.tryParse(withScheme);
    if (uri == null) return null;
    if (uri.host.isEmpty) return null;
    if (uri.scheme != 'http' && uri.scheme != 'https') return null;

    final normalized = uri.replace(query: null, fragment: null).toString();
    return normalized.endsWith('/')
        ? normalized.substring(0, normalized.length - 1)
        : normalized;
  }
}
