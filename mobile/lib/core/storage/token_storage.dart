import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Persists the authenticated user's ID.
///
/// Secure storage is preferred. If the platform build is missing the
/// required entitlement during local desktop demos, this falls back to a
/// temp-file store so login can still complete.
class TokenStorage {
  static const _storage = FlutterSecureStorage();
  static const _keyUserId = 'user_id';
  static final File _fallbackFile = File(
    '${Directory.systemTemp.path}/smart_vending_user_id.txt',
  );

  Future<void> saveUserId(String userId) async {
    try {
      await _storage.write(key: _keyUserId, value: userId);
    } catch (_) {
      await _fallbackFile.writeAsString(userId, flush: true);
    }
  }

  Future<String?> getUserId() async {
    try {
      final value = await _storage.read(key: _keyUserId);
      if (value != null && value.isNotEmpty) {
        return value;
      }
    } catch (_) {
      // Fall through to temp-file fallback.
    }

    if (await _fallbackFile.exists()) {
      final value = await _fallbackFile.readAsString();
      return value.trim().isEmpty ? null : value.trim();
    }

    return null;
  }

  Future<void> clearAll() async {
    try {
      await _storage.deleteAll();
    } catch (_) {
      // Ignore and clear fallback storage below.
    }

    if (await _fallbackFile.exists()) {
      await _fallbackFile.delete();
    }
  }
}
