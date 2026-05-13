import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'package:smart_vending_app/features/auth/data/models/user_model.dart';

/// Persists JWT credentials and the current user summary.
///
/// Secure storage is preferred. If the platform build is missing the
/// required entitlement during local desktop demos, this falls back to a
/// temp-file store so development flows can still complete.
class TokenStorage {
  static const _storage = FlutterSecureStorage();
  static const _keyAccessToken = 'access_token';
  static const _keyRefreshToken = 'refresh_token';
  static const _keyUser = 'current_user';
  static const _keyUserId = 'user_id';
  static final File _fallbackFile = File(
    '${Directory.systemTemp.path}/smart_vending_auth.json',
  );

  Future<void> saveSession({
    required String accessToken,
    required String refreshToken,
    required UserModel user,
  }) async {
    await _writeAll({
      _keyAccessToken: accessToken,
      _keyRefreshToken: refreshToken,
      _keyUser: jsonEncode(user.toJson()),
      _keyUserId: user.id,
    });
  }

  Future<void> updateTokens({
    required String accessToken,
    required String refreshToken,
  }) async {
    final values = await _readAll();
    values[_keyAccessToken] = accessToken;
    values[_keyRefreshToken] = refreshToken;
    await _writeAll(values);
  }

  Future<void> saveUser(UserModel user) async {
    final values = await _readAll();
    values[_keyUser] = jsonEncode(user.toJson());
    values[_keyUserId] = user.id;
    await _writeAll(values);
  }

  Future<String?> getAccessToken() async {
    return (await _readAll())[_keyAccessToken];
  }

  Future<String?> getRefreshToken() async {
    return (await _readAll())[_keyRefreshToken];
  }

  Future<UserModel?> getUser() async {
    final raw = (await _readAll())[_keyUser];
    if (raw == null || raw.isEmpty) return null;
    final decoded = jsonDecode(raw);
    if (decoded is! Map<String, dynamic>) return null;
    return UserModel.fromJson(decoded);
  }

  Future<void> saveUserId(String userId) async {
    final values = await _readAll();
    values[_keyUserId] = userId;
    await _writeAll(values);
  }

  Future<String?> getUserId() async {
    final values = await _readAll();
    final userJson = values[_keyUser];
    if (userJson != null && userJson.isNotEmpty) {
      final decoded = jsonDecode(userJson);
      if (decoded is Map<String, dynamic>) {
        return decoded['id'] as String?;
      }
    }
    return values[_keyUserId];
  }

  Future<void> clearAll() async {
    try {
      await _storage.delete(key: _keyAccessToken);
      await _storage.delete(key: _keyRefreshToken);
      await _storage.delete(key: _keyUser);
      await _storage.delete(key: _keyUserId);
    } catch (_) {
      // Ignore and clear fallback storage below.
    }

    if (await _fallbackFile.exists()) {
      await _fallbackFile.delete();
    }
  }

  Future<Map<String, String>> _readAll() async {
    try {
      final secureValues = <String, String>{};
      for (final key in [
        _keyAccessToken,
        _keyRefreshToken,
        _keyUser,
        _keyUserId,
      ]) {
        final value = await _storage.read(key: key);
        if (value != null && value.isNotEmpty) {
          secureValues[key] = value;
        }
      }
      if (secureValues.isNotEmpty) {
        return secureValues;
      }
    } catch (_) {
      // Fall through to temp-file fallback.
    }

    if (!await _fallbackFile.exists()) return {};
    final raw = await _fallbackFile.readAsString();
    if (raw.trim().isEmpty) return {};
    final decoded = jsonDecode(raw);
    if (decoded is! Map<String, dynamic>) return {};
    return decoded.map((key, value) => MapEntry(key, value.toString()));
  }

  Future<void> _writeAll(Map<String, String> values) async {
    try {
      for (final entry in values.entries) {
        await _storage.write(key: entry.key, value: entry.value);
      }
    } catch (_) {
      await _fallbackFile.writeAsString(jsonEncode(values), flush: true);
    }
  }
}
