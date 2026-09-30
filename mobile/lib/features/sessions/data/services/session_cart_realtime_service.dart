import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';

typedef TempCartSnapshotHandler = void Function(LiveTempCartModel snapshot);

/// Maintains one authenticated WebSocket for the cart currently shown by the
/// app. A disconnected socket reconnects automatically with bounded backoff;
/// normal REST polling remains available as a fallback in SessionProvider.
class SessionCartRealtimeService {
  final TokenStorage _tokenStorage;
  final BackendConfigStorage _backendConfigStorage;

  WebSocket? _socket;
  StreamSubscription<dynamic>? _subscription;
  Timer? _reconnectTimer;
  String? _sessionId;
  TempCartSnapshotHandler? _onSnapshot;
  int _generation = 0;
  int _reconnectAttempt = 0;

  SessionCartRealtimeService({
    required TokenStorage tokenStorage,
    required BackendConfigStorage backendConfigStorage,
  }) : _tokenStorage = tokenStorage,
       _backendConfigStorage = backendConfigStorage;

  String? get sessionId => _sessionId;

  void watchSession({
    required String sessionId,
    required TempCartSnapshotHandler onSnapshot,
  }) {
    if (_sessionId == sessionId && _socket != null) {
      _onSnapshot = onSnapshot;
      return;
    }

    stop();
    _sessionId = sessionId;
    _onSnapshot = onSnapshot;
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
    if (socket != null) {
      unawaited(socket.close(WebSocketStatus.normalClosure));
    }
    _sessionId = null;
    _onSnapshot = null;
    _reconnectAttempt = 0;
  }

  Future<void> _connect(int generation) async {
    final sessionId = _sessionId;
    if (generation != _generation || sessionId == null) return;

    try {
      final accessToken = await _tokenStorage.getAccessToken();
      if (accessToken == null || accessToken.isEmpty) {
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
        jsonEncode({'type': 'authenticate', 'access_token': accessToken}),
      );
      _subscription = socket.listen(
        (raw) => _handleMessage(raw, sessionId, generation),
        onDone: () => _handleDisconnect(generation),
        onError: (_) => _handleDisconnect(generation),
        cancelOnError: true,
      );
    } catch (_) {
      _scheduleReconnect(generation);
    }
  }

  void _handleMessage(dynamic raw, String sessionId, int generation) {
    if (generation != _generation || sessionId != _sessionId) return;

    try {
      final decoded = jsonDecode(raw.toString());
      if (decoded is! Map<String, dynamic>) return;
      final type = decoded['type'];
      if (type != 'temp_cart.updated' &&
          type != 'temp_cart.snapshot' &&
          type != 'cart.updated') {
        return;
      }

      final data = decoded['cart'] ?? decoded['data'];
      if (data is! Map<String, dynamic>) return;
      final snapshot = LiveTempCartModel.fromJson(data);
      if (snapshot.sessionId == sessionId) {
        _onSnapshot?.call(snapshot);
      }
    } catch (_) {
      // Ignore malformed events and keep the socket alive for the next one.
    }
  }

  void _handleDisconnect(int generation) {
    if (generation != _generation) return;
    _socket = null;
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
