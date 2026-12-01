import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';

class PendingTopUp {
  final String key;
  final int amount;
  final String? description;
  const PendingTopUp({
    required this.key,
    required this.amount,
    this.description,
  });
  Map<String, dynamic> toJson() => {
    'key': key,
    'amount': amount,
    'description': description,
  };
  factory PendingTopUp.fromJson(Map<String, dynamic> json) => PendingTopUp(
    key: json['key'] as String,
    amount: json['amount'] as int,
    description: json['description'] as String?,
  );
}

/// Atomic credential records and independently persisted payment attempts.
/// The existing desktop-demo fallback is an atomic journal, never a partial
/// secure-storage snapshot. Operations serialize across TokenStorage instances.
class TokenStorage {
  static const _storage = FlutterSecureStorage();
  static const _authRecord = 'auth_session_v2';
  static const _paymentAttempts = 'pending_payment_attempts';
  static const _topupAttempts = 'pending_wallet_topups';
  static const _authKeys = [
    'access_token',
    'refresh_token',
    'current_user',
    'user_id',
  ];
  static Future<void> _operations = Future<void>.value();
  final File? _injectedFallback;
  TokenStorage({File? fallbackFile}) : _injectedFallback = fallbackFile;
  File get _fallback =>
      _injectedFallback ??
      File('${Directory.systemTemp.path}/smart_vending_auth.json');

  Future<T> _serialized<T>(Future<T> Function() action) {
    final result = _operations.then((_) => action());
    _operations = result.then<void>(
      (_) {},
      onError: (Object _, StackTrace _) {},
    );
    return result;
  }

  Future<void> saveSession({
    required String accessToken,
    required String refreshToken,
    required UserModel user,
  }) => _serialized(
    () => _writeAuth({
      'access_token': accessToken,
      'refresh_token': refreshToken,
      'current_user': jsonEncode(user.toJson()),
      'user_id': user.id,
    }),
  );

  Future<void> updateTokens({
    required String accessToken,
    required String refreshToken,
  }) => _serialized(() async {
    final values = await _readAll();
    values['access_token'] = accessToken;
    values['refresh_token'] = refreshToken;
    await _writeAuth(values);
  });

  Future<void> saveUser(UserModel user) => _serialized(() async {
    final values = await _readAll();
    values['current_user'] = jsonEncode(user.toJson());
    values['user_id'] = user.id;
    await _writeAuth(values);
  });

  Future<String?> getAccessToken() =>
      _serialized(() async => (await _readAll())['access_token']);
  Future<String?> getRefreshToken() =>
      _serialized(() async => (await _readAll())['refresh_token']);
  Future<UserModel?> getUser() => _serialized(() async {
    final raw = (await _readAll())['current_user'];
    return raw == null || raw.isEmpty
        ? null
        : UserModel.fromJson(jsonDecode(raw) as Map<String, dynamic>);
  });
  Future<void> saveUserId(String userId) => _serialized(() async {
    final values = await _readAll();
    values['user_id'] = userId;
    await _writeAuth(values);
  });
  Future<String?> getUserId() => _serialized(() async {
    final values = await _readAll();
    final user = values['current_user'];
    return user == null
        ? values['user_id']
        : (jsonDecode(user) as Map)['id'] as String?;
  });

  Future<void> clearAll() => _serialized(() async {
    // A single empty auth record prevents partially deleted legacy tokens from
    // reappearing. Pending order keys survive logout/auth refresh failures.
    await _writeAuth({});
    for (final key in _authKeys) {
      try {
        await _storage.delete(key: key);
      } catch (_) {
        /* Auth tombstone wins. */
      }
    }
  });

  Future<Map<String, String>> _journal() async {
    final file = _fallback;
    if (!await file.exists()) return {};
    final raw = await file.readAsString();
    if (raw.trim().isEmpty) return {};
    return (jsonDecode(raw) as Map).map(
      (key, value) => MapEntry(key.toString(), value.toString()),
    );
  }

  Future<void> _saveJournal(Map<String, String> values) async {
    final file = _fallback;
    final temporary = File('${file.path}.next');
    await temporary.writeAsString(jsonEncode(values), flush: true);
    await temporary.rename(file.path);
  }

  // Unknown credentials must not be treated as absent during read/modify/write.
  Future<String?> _secureRead(String key) => _storage.read(key: key);
  Future<Map<String, String>> _readAll() async {
    final journal = await _journal();
    final auth = journal[_authRecord] ?? await _secureRead(_authRecord);
    final values = <String, String>{};
    if (auth != null) {
      values.addAll(
        (jsonDecode(auth) as Map).map(
          (key, value) => MapEntry(key.toString(), value.toString()),
        ),
      );
    } else {
      // Read old installs without rewriting credentials or financial data.
      for (final key in _authKeys) {
        final value = journal[key] ?? await _secureRead(key);
        if (value != null) values[key] = value;
      }
    }
    return values;
  }

  Future<Map<String, dynamic>> _readAttempts() async {
    final journal = await _journal();
    // An unreadable secure namespace is not an empty namespace. Abort before
    // HTTP rather than manufacture a replacement for an uncertain request.
    final raw =
        journal[_paymentAttempts] ?? await _storage.read(key: _paymentAttempts);
    return Map<String, dynamic>.from(jsonDecode(raw ?? '{}') as Map);
  }

  Future<void> _writeAuth(Map<String, String> values) => _writeRecord(
    _authRecord,
    jsonEncode(
      Map.fromEntries(
        values.entries.where((entry) => _authKeys.contains(entry.key)),
      ),
    ),
  );

  Future<void> _writeRecord(String key, String value) async {
    final journal = await _journal();
    // If a previous write fell back, journal the replacement before touching
    // secure storage. A crash during migration cannot revive the older value.
    if (journal.containsKey(key)) {
      journal[key] = value;
      await _saveJournal(journal);
    }
    try {
      await _storage.write(
        key: key,
        value: value,
      ); // One atomic namespace write.
    } catch (_) {
      journal[key] = value;
      if (key == _authRecord) {
        for (final legacy in _authKeys) {
          journal.remove(legacy);
        }
      }
      await _saveJournal(journal);
      return;
    }
    journal.remove(key);
    if (key == _authRecord) {
      for (final legacy in _authKeys) {
        journal.remove(legacy);
      }
    }
    if (journal.isNotEmpty || await _fallback.exists()) {
      await _saveJournal(journal);
    }
  }

  Future<String> getOrCreatePaymentKey(String orderId) => _serialized(() async {
    final attempts = await _readAttempts();
    if (attempts[orderId] case final String key) return key;
    final key =
        'order-payment-$orderId-${DateTime.now().microsecondsSinceEpoch}';
    attempts[orderId] = key;
    await _writeRecord(_paymentAttempts, jsonEncode(attempts));
    return key;
  });
  Future<void> clearPaymentKey(String orderId) => _serialized(() async {
    final attempts = await _readAttempts();
    attempts.remove(orderId);
    await _writeRecord(_paymentAttempts, jsonEncode(attempts));
  });

  Future<Map<String, dynamic>> _readTopups() async {
    final journal = await _journal();
    final raw =
        journal[_topupAttempts] ?? await _storage.read(key: _topupAttempts);
    return Map<String, dynamic>.from(jsonDecode(raw ?? '{}') as Map);
  }

  Future<PendingTopUp?> getPendingTopup(String userId) => _serialized(() async {
    final raw = (await _readTopups())[userId];
    return raw == null
        ? null
        : PendingTopUp.fromJson(Map<String, dynamic>.from(raw as Map));
  });

  Future<PendingTopUp> getOrCreateTopup(
    String userId,
    int amount,
    String? description,
  ) => _serialized(() async {
    final attempts = await _readTopups();
    final existing = attempts[userId];
    if (existing != null) {
      return PendingTopUp.fromJson(Map<String, dynamic>.from(existing as Map));
    }
    final attempt = PendingTopUp(
      key: 'wallet-topup-$userId-${DateTime.now().microsecondsSinceEpoch}',
      amount: amount,
      description: description,
    );
    attempts[userId] = attempt.toJson();
    await _writeRecord(_topupAttempts, jsonEncode(attempts));
    return attempt;
  });

  Future<void> clearTopup(String userId, String key) => _serialized(() async {
    final attempts = await _readTopups();
    if ((attempts[userId] as Map?)?['key'] != key) return;
    attempts.remove(userId);
    await _writeRecord(_topupAttempts, jsonEncode(attempts));
  });

  // Keep real provider-backed requests separate from the legacy mock attempts.
  Future<PendingTopUp?> getPendingPayosTopup(String userId) =>
      getPendingTopup('payos:$userId');
  Future<PendingTopUp> getOrCreatePayosTopup(
    String userId,
    int amount,
    String? description,
  ) => getOrCreateTopup('payos:$userId', amount, description);
  Future<void> clearPayosTopup(String userId, String key) =>
      clearTopup('payos:$userId', key);

  Future<void> savePendingPayosTopup(String userId, PendingTopUp pending) =>
      _serialized(() async {
        final attempts = await _readTopups();
        final account = 'payos:$userId';
        final old = attempts[account] as Map?;
        if (old != null && old['key'] != pending.key) {
          throw StateError(
            'Another uncertain payOS request must be resolved first.',
          );
        }
        attempts[account] = pending.toJson();
        await _writeRecord(_topupAttempts, jsonEncode(attempts));
      });
}
