import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_balance_model.dart';

typedef TempCartSnapshotHandler = void Function(LiveTempCartModel snapshot);
typedef SessionLifecycleHandler = void Function(SessionLifecycleModel snapshot);
typedef SessionBalanceHandler = void Function(SessionBalanceModel snapshot);

/// Maintains one authenticated WebSocket for the cart currently shown by the
/// app. A disconnected socket reconnects automatically with bounded backoff;
/// normal REST polling remains available as a fallback in SessionProvider.
class SessionCartRealtimeService {
  final TokenStorage _tokenStorage;
  final BackendConfigStorage _backendConfigStorage;

  VoidCallback? onConnected;
  WebSocket? _socket;
  StreamSubscription<dynamic>? _subscription;
  Timer? _reconnectTimer;
  String? _sessionId;
  TempCartSnapshotHandler? _onSnapshot;
  SessionLifecycleHandler? _onLifecycle;
  SessionBalanceHandler? _onBalance;
  int _generation = 0;
  int _reconnectAttempt = 0;
  bool _authenticated = false;

  SessionCartRealtimeService({
    required TokenStorage tokenStorage,
    required BackendConfigStorage backendConfigStorage,
  }) : _tokenStorage = tokenStorage,
       _backendConfigStorage = backendConfigStorage;

  String? get sessionId => _sessionId;
  bool get isConnected => _socket != null && _authenticated;

  void watchSession({
    required String sessionId,
    required TempCartSnapshotHandler onSnapshot,
    SessionLifecycleHandler? onLifecycle,
    SessionBalanceHandler? onBalance,
  }) {
    if (_sessionId == sessionId) {
      // Preserve an in-flight connection or reconnect backoff as well as a
      // live socket when the session list refreshes.
      _onSnapshot = onSnapshot;
      _onLifecycle = onLifecycle;
      _onBalance = onBalance;
      return;
    }

    stop();
    _sessionId = sessionId;
    _onSnapshot = onSnapshot;
    _onLifecycle = onLifecycle;
    _onBalance = onBalance;
    final generation = _generation;
    unawaited(_connect(generation));
  }

  void stop() {
    _generation += 1;
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    unawaited(_subscription?.cancel());
    _subscription = null;
    final socket = _socket;
    _socket = null;
    _authenticated = false;
    if (socket != null) {
      unawaited(socket.close(WebSocketStatus.normalClosure));
    }
    _sessionId = null;
    _onSnapshot = null;
    _onLifecycle = null;
    _onBalance = null;
    _reconnectAttempt = 0;
  }

  Future<void> _connect(int generation) async {
    final sessionId = _sessionId;
    if (generation != _generation || sessionId == null) return;

    try {
      final accessToken = await _tokenStorage.getAccessToken();
      if (accessToken == null || accessToken.isEmpty) {
        debugPrint('WS_CONNECT_FAILED session=$sessionId reason=missing_token');
        _scheduleReconnect(generation);
        return;
      }

      final baseUrl = await _backendConfigStorage.getBaseUrl();
      final apiUrl = BackendConfigStorage.apiBaseUrl(baseUrl);
      final httpUri = Uri.parse(apiUrl);
      final basePath = httpUri.path.endsWith('/')
          ? httpUri.path.substring(0, httpUri.path.length - 1)
          : httpUri.path;
      final websocketUri = httpUri.replace(
        scheme: httpUri.scheme == 'https' ? 'wss' : 'ws',
        path: '$basePath/ws/sessions/$sessionId/temp-cart',
        query: null,
        fragment: null,
      );

      debugPrint('WS_CONNECTING session=$sessionId url=$websocketUri');
      final socket = await WebSocket.connect(
        websocketUri.toString(),
      ).timeout(const Duration(seconds: 8));
      if (generation != _generation || sessionId != _sessionId) {
        await socket.close(WebSocketStatus.normalClosure);
        return;
      }

      _socket = socket;
      _reconnectAttempt = 0;
      socket.pingInterval = const Duration(seconds: 20);
      socket.add(
        jsonEncode({
          'type': 'authenticate',
          'access_token': accessToken,
          'include_lifecycle': _onLifecycle != null,
          if (_onBalance != null) 'include_balance': true,
        }),
      );
      _subscription = socket.listen(
        (raw) => _handleMessage(raw, sessionId, generation),
        onDone: () => _handleDisconnect(generation),
        onError: (Object error) {
          debugPrint('WS_CONNECTION_ERROR session=$sessionId error=$error');
          _handleDisconnect(generation);
        },
        cancelOnError: true,
      );
    } catch (error) {
      if (generation != _generation || sessionId != _sessionId) return;
      debugPrint('WS_CONNECT_FAILED session=$sessionId error=$error');
      _scheduleReconnect(generation);
    }
  }

  void _handleMessage(dynamic raw, String sessionId, int generation) {
    if (generation != _generation || sessionId != _sessionId) return;
    final receivedAt = DateTime.now().millisecondsSinceEpoch;
    final receiveTimer = Stopwatch()..start();

    try {
      final decoded = jsonDecode(raw.toString());
      if (decoded is! Map<String, dynamic>) {
        throw const FormatException('WebSocket message must be a JSON object');
      }
      final type = decoded['type'];
      if (type == 'session.balance' || type == 'session.balance.snapshot') {
        final balance = SessionBalanceModel.fromJson(
          decoded['data'] as Map<String, dynamic>,
        );
        if (balance.sessionId == sessionId) _onBalance?.call(balance);
        return;
      }
      debugPrint('WS_MESSAGE_RECEIVED type=$type');
      if (type == 'temp_cart.connected') {
        _authenticated = true;
        onConnected?.call();
        debugPrint('WS_CONNECTED session=$sessionId');
        return;
      }
      if (type == 'session.status' || type == 'session.status.snapshot') {
        final data = decoded['data'];
        if (data is Map<String, dynamic>) {
          final lifecycle = SessionLifecycleModel.fromJson({
            ...data,
            'trace': {
              if (data['trace'] is Map<String, dynamic>)
                ...data['trace'] as Map<String, dynamic>,
              if (data['status'] == 'processing' ||
                  data['status'] == 'payment_processing')
                'flutter_processing_received_at_unix_ms': receivedAt,
              if (data['status'] == 'completed')
                'flutter_receipt_received_at_unix_ms': receivedAt,
              'flutter_parse_ms': receiveTimer.elapsedMicroseconds / 1000,
            },
          });
          if (lifecycle.sessionId == sessionId) _onLifecycle?.call(lifecycle);
        } else {
          throw const FormatException(
            'Lifecycle message is missing its data object',
          );
        }
        return;
      }
      if (type != 'temp_cart.updated' &&
          type != 'temp_cart.snapshot' &&
          type != 'cart.updated') {
        return;
      }

      final data = decoded['cart'] ?? decoded['data'];
      if (data is! Map<String, dynamic>) {
        throw const FormatException(
          'Cart message is missing its snapshot object',
        );
      }
      final snapshot = LiveTempCartModel.fromJson({
        ...data,
        'latency_trace': {
          if (decoded['trace'] is Map<String, dynamic>)
            ...decoded['trace'] as Map<String, dynamic>,
          'flutter_received_at_unix_ms': receivedAt,
          'flutter_parse_ms': receiveTimer.elapsedMicroseconds / 1000,
        },
      });
      if (snapshot.sessionId == sessionId) {
        _onSnapshot?.call(snapshot);
      }
    } catch (error, stackTrace) {
      // Preserve the connection for the next event, but never hide parse errors.
      debugPrint('WS_MESSAGE_PARSE_ERROR session=$sessionId error=$error');
      debugPrintStack(
        stackTrace: stackTrace,
        label: 'WebSocket cart/lifecycle parsing',
      );
    }
  }

  void _handleDisconnect(int generation) {
    if (generation != _generation) return;
    debugPrint(
      'WS_DISCONNECTED session=$_sessionId '
      'code=${_socket?.closeCode} reason=${_socket?.closeReason}',
    );
    _socket = null;
    _authenticated = false;
    _subscription = null;
    _scheduleReconnect(generation);
  }

  void _scheduleReconnect(int generation) {
    if (generation != _generation || _sessionId == null) return;
    if (_reconnectTimer?.isActive ?? false) return;

    final seconds = switch (_reconnectAttempt) {
      0 => 1,
      1 => 2,
      2 => 4,
      _ => 8,
    };
    _reconnectAttempt += 1;
    _reconnectTimer = Timer(Duration(seconds: seconds), () {
      _reconnectTimer = null;
      unawaited(_connect(generation));
    });
  }
}
