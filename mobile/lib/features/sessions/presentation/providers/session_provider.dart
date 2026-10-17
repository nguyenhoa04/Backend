import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/constants/app_constants.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/sessions/data/models/cabinet_live_telemetry_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/open_cabinet_session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_balance_model.dart';
import 'package:smart_vending_app/features/sessions/data/repositories/session_repository.dart';
import 'package:smart_vending_app/features/sessions/data/services/session_cart_realtime_service.dart';

/// Shopping session state.
class SessionProvider extends ChangeNotifier {
  final SessionRepository _repo;
  final SessionCartRealtimeService? _realtimeService;
  final Future<void> Function()? onFinancialRefresh;

  SessionProvider({
    required SessionRepository repo,
    SessionCartRealtimeService? realtimeService,
    this.onFinancialRefresh,
  }) : _repo = repo,
       _realtimeService = realtimeService;

  List<SessionModel> _sessions = [];
  SessionModel? _currentSession;
  CabinetLiveTelemetryModel? _liveTelemetry;
  LiveTempCartModel? _liveTempCart;
  SessionLifecycleModel? _lifecycle;
  SessionBalanceModel? _balance;
  String? _watchedLifecycleSessionId;
  bool _isLoading = false;
  bool _isRefreshing = false;
  bool _hasLoaded = false;
  String? _error;
  AppException? unlockError;
  Timer? _pollTimer;
  String? _pollingUserId;

  List<SessionModel> get sessions => _sessions;
  SessionModel? get currentSession => _currentSession;
  CabinetLiveTelemetryModel? get liveTelemetry => _liveTelemetry;
  LiveTempCartModel? get liveTempCart => _liveTempCart;
  int? get localCartVersion => _liveTempCart?.cartVersion;
  SessionLifecycleModel? get lifecycle => _lifecycle;
  SessionBalanceModel? get balance => _balance;
  bool get isLoading => _isLoading;
  bool get isRefreshing => _isRefreshing;
  bool get hasLoaded => _hasLoaded;
  String? get error => _error;
  SessionModel? get activeSession => _sessions.cast<SessionModel?>().firstWhere(
    (session) => session?.isActive ?? false,
    orElse: () => null,
  );
  bool get hasSessions => _sessions.isNotEmpty;
  bool get hasActiveSession => activeSession != null;

  Future<OpenCabinetSessionModel> openCabinet(String cabinetId) async {
    _error = null;
    unlockError = null;
    try {
      return await _repo.openCabinet(cabinetId);
    } on AppException catch (error) {
      unlockError = error;
      notifyListeners();
      rethrow;
    }
  }

  Future<SessionModel?> requestUnlock(String cabinetCode) async {
    _error = null;
    unlockError = null;
    try {
      final session = await _repo.requestUnlock(cabinetCode);
      if (session != null) mergeSession(session);
      notifyListeners();
      return session;
    } on AppException catch (error) {
      unlockError = error;
      notifyListeners();
      rethrow;
    }
  }

  Future<void> loadSessions({String? userId, bool silent = false}) async {
    if (silent) {
      _isRefreshing = true;
      notifyListeners();
    } else {
      _setLoading(true);
      _error = null;
    }

    try {
      final current = await _repo.getCurrentSession();
      _sessions = current == null ? [] : [current];
      _sessions.sort((a, b) => b.createdAt.compareTo(a.createdAt));
      _syncCurrentSession();
      _syncRealtimeCart();
      await _refreshTelemetry(silent: true);
      await _refreshTempCart(silent: true);
      await _refreshCheckoutState();
      _hasLoaded = true;
    } on AppException catch (e) {
      if (!silent) {
        _error = e.message;
      }
    } finally {
      if (silent) {
        _isRefreshing = false;
        notifyListeners();
      } else {
        _setLoading(false);
      }
    }
  }

  Future<void> loadSession(String sessionId, {bool silent = false}) async {
    if (silent) {
      _isRefreshing = true;
      notifyListeners();
    } else {
      _setLoading(true);
      _error = null;
    }

    try {
      final session = await _repo.getSessionById(sessionId);
      _upsertSession(session);
      _currentSession = session;
      _syncRealtimeCart();
      await _refreshTelemetry(silent: true);
      await _refreshTempCart(silent: true);
      await _refreshCheckoutState();
      _hasLoaded = true;
    } on AppException catch (e) {
      if (!silent) {
        _error = e.message;
      }
    } finally {
      if (silent) {
        _isRefreshing = false;
        notifyListeners();
      } else {
        _setLoading(false);
      }
    }
  }

  void selectSession(SessionModel session) {
    _currentSession = session;
    _syncRealtimeCart();
    unawaited(_refreshTelemetry(silent: true));
    unawaited(_refreshTempCart(silent: true));
    notifyListeners();
  }

  void mergeSession(SessionModel session, {bool select = true}) {
    _upsertSession(session);
    if (select) {
      _currentSession = session;
    }
    _syncRealtimeCart();
    unawaited(_refreshTelemetry(silent: true));
    unawaited(_refreshTempCart(silent: true));
    _hasLoaded = true;
    notifyListeners();
  }

  Future<void> refresh({String? userId}) async {
    await loadSessions(userId: userId, silent: true);

    if (_currentSession != null) {
      await loadSession(_currentSession!.id, silent: true);
    }

    await _refreshTelemetry(silent: true);
    await _refreshTempCart(silent: true);
  }

  Future<void> loadTempCartForSession(
    String sessionId, {
    bool silent = true,
    bool fallbackOnly = false,
  }) async {
    if (fallbackOnly && _hasRealtimeCart(sessionId)) return;
    try {
      final snapshot = await _repo.getLatestSessionTempCart(sessionId);
      _setLiveTempCartIfNewer(snapshot);
      _error = null;
    } on AppException catch (e) {
      if (e.statusCode == 404) {
        if (_liveTempCart?.sessionId != sessionId) {
          _liveTempCart = null;
        }
      } else if (!silent) {
        _error = e.message;
      }
    } finally {
      notifyListeners();
    }
  }

  /// Selects the session whose cart must be delivered in real time.
  /// The periodic REST refresh remains active as a recovery path.
  void watchTempCartForSession(String sessionId) {
    _watchRealtimeSession(sessionId);
  }

  Future<void> loadBalanceForSession(
    String sessionId, {
    bool fallbackOnly = false,
  }) async {
    try {
      final snapshot = await _repo.getSessionBalance(sessionId);
      _setBalance(snapshot);
    } on AppException {
      // Keep the last authoritative value while disconnected.
    }
  }

  void _setBalance(SessionBalanceModel snapshot) {
    if (snapshot.sessionId != _watchedLifecycleSessionId) return;
    if (_balance != null && !snapshot.isNewerThan(_balance!)) return;
    _balance = snapshot;
    notifyListeners();
  }

  Future<void> loadLifecycleForSession(
    String sessionId, {
    bool fallbackOnly = false,
  }) async {
    try {
      final snapshot = await _repo.getSessionLifecycle(sessionId);
      if (_watchedLifecycleSessionId != sessionId) return;
      _setLifecycle(snapshot);
      notifyListeners();
    } on AppException {
      // The authenticated socket remains primary; an unavailable fallback
      // must not replace a known payment result with a guessed state.
    }
  }

  bool _hasRealtimeCart(String sessionId) =>
      _realtimeService?.sessionId == sessionId &&
      (_realtimeService?.isConnected ?? false);

  void startPolling({
    required String userId,
    Duration interval = const Duration(seconds: 5),
  }) {
    _pollingUserId = userId;
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(interval, (_) async {
      if (!(_realtimeService?.isConnected ?? false)) {
        await loadSessions(userId: _pollingUserId, silent: true);
      } else {
        // Recover missed balance/lifecycle events even if the socket looks
        // healthy. Independent version guards keep delayed REST data safe.
        await _refreshCheckoutState();
      }
    });
  }

  void stopPolling() {
    _pollTimer?.cancel();
    _pollTimer = null;
  }

  void clear() {
    unlockError = null;
    stopPolling();
    _realtimeService?.stop();
    _sessions = [];
    _currentSession = null;
    _liveTelemetry = null;
    _liveTempCart = null;
    _lifecycle = null;
    _balance = null;
    _watchedLifecycleSessionId = null;
    _isLoading = false;
    _isRefreshing = false;
    _hasLoaded = false;
    _error = null;
    _pollingUserId = null;
    notifyListeners();
  }

  @override
  void dispose() {
    stopPolling();
    _realtimeService?.stop();
    super.dispose();
  }

  void _syncCurrentSession() {
    final SessionModel? selectedSession = _currentSession == null
        ? null
        : _sessions.cast<SessionModel?>().firstWhere(
            (session) => session?.id == _currentSession!.id,
            orElse: () => null,
          );

    _currentSession =
        activeSession ??
        selectedSession ??
        (_sessions.isNotEmpty ? _sessions.first : null);
  }

  void _syncRealtimeCart() {
    final session = _currentSession;
    _selectWatchedSession(session?.id);
    if (session == null || !session.isActive) {
      _realtimeService?.stop();
      return;
    }
    _watchRealtimeSession(session.id);
  }

  void _watchRealtimeSession(String sessionId) {
    _selectWatchedSession(sessionId);
    final realtimeService = _realtimeService;
    if (realtimeService == null) return;

    if (realtimeService.sessionId != sessionId &&
        _liveTempCart?.sessionId != sessionId) {
      _liveTempCart = null;
    }
    realtimeService.onConnected = () {
      unawaited(_refreshCheckoutState());
      final refresh = onFinancialRefresh;
      if (refresh != null) unawaited(refresh());
    };
    realtimeService.watchSession(
      sessionId: sessionId,
      onSnapshot: (snapshot) {
        if (realtimeService.sessionId != snapshot.sessionId) return;
        _setLiveTempCartIfNewer(snapshot, fromWebSocket: true);
        _error = null;
        notifyListeners();
      },
      onLifecycle: (snapshot) {
        if (realtimeService.sessionId != snapshot.sessionId) return;
        _setLifecycle(snapshot);
        notifyListeners();
      },
      onBalance: _setBalance,
    );
  }

  void _selectWatchedSession(String? sessionId) {
    if (_watchedLifecycleSessionId == sessionId) return;
    _lifecycle = null;
    _balance = null;
    _liveTempCart = null;
    _watchedLifecycleSessionId = sessionId;
  }

  Future<void> _refreshCheckoutState() async {
    final sessionId = _currentSession?.id;
    if (sessionId == null) return;
    await Future.wait([
      loadBalanceForSession(sessionId),
      loadLifecycleForSession(sessionId),
    ]);
  }

  void _setLifecycle(SessionLifecycleModel snapshot) {
    if (_lifecycle?.sessionId == snapshot.sessionId) {
      if (_lifecycle!.lifecycleVersion != null &&
          (snapshot.lifecycleVersion == null ||
              snapshot.lifecycleVersion! <= _lifecycle!.lifecycleVersion!)) {
        debugPrint(
          'CHECKOUT_STALE_IGNORED session=${snapshot.sessionId} version=${snapshot.lifecycleVersion}',
        );
        return;
      }
      if (snapshot.lifecycleVersion == null &&
          _lifecycle!.updatedAt.isAfter(snapshot.updatedAt)) {
        return;
      }
      if (_lifecycle!.isCompleted && !snapshot.isCompleted) return;
    }
    _lifecycle = snapshot;
    final refresh = onFinancialRefresh;
    if (refresh != null) unawaited(refresh());
    final receivedAt = DateTime.now().millisecondsSinceEpoch;
    debugPrint(
      'CHECKOUT_RECORD ${jsonEncode({...?snapshot.trace, 'session_id': snapshot.sessionId, if (snapshot.status == 'processing' || snapshot.status == 'payment_processing') 'flutter_processing_received_at_unix_ms': receivedAt, if (snapshot.isCompleted) 'flutter_receipt_received_at_unix_ms': receivedAt, 'lifecycle_version': snapshot.lifecycleVersion})}',
    );
    if (snapshot.session != null) {
      _upsertSession(snapshot.session!);
      if (_currentSession == null ||
          _currentSession!.id == snapshot.sessionId) {
        _currentSession = snapshot.session;
      }
    }
  }

  void _setLiveTempCartIfNewer(
    LiveTempCartModel snapshot, {
    bool fromWebSocket = false,
  }) {
    final watchedSessionId = _watchedLifecycleSessionId;
    if (watchedSessionId != null && snapshot.sessionId != watchedSessionId) {
      debugPrint(
        'WS_CART_IGNORED reason=wrong_session '
        'current=$watchedSessionId incoming=${snapshot.sessionId}',
      );
      return;
    }
    final current = _liveTempCart;
    final applyTimer = Stopwatch()..start();
    final incomingTime = snapshot.updatedAt.toUtc();
    final currentTime = current?.updatedAt.toUtc();
    if (current != null && current.sessionId == snapshot.sessionId) {
      if (current.cartVersion != null) {
        if (snapshot.cartVersion == null ||
            snapshot.cartVersion! <= current.cartVersion!) {
          debugPrint(
            'WS_CART_IGNORED reason=stale_version '
            'current=${current.cartVersion} incoming=${snapshot.cartVersion}',
          );
          return;
        }
      }
      // Once product_interaction owns the cart, telemetry cannot replace it.
      // Its receive-time can be later (or more precise) than SQLite's event
      // timestamp without representing a newer commerce state.
      if (current.isAuthoritative && !snapshot.isAuthoritative) {
        debugPrint(
          'WS_CART_IGNORED reason=non_authoritative_snapshot '
          'current=${currentTime!.toIso8601String()} incoming=${incomingTime.toIso8601String()}',
        );
        return;
      }
      final becomesAuthoritative =
          snapshot.isAuthoritative && !current.isAuthoritative;
      if (snapshot.cartVersion == null &&
          !becomesAuthoritative &&
          incomingTime.isBefore(currentTime!)) {
        debugPrint(
          'WS_CART_IGNORED reason=older_snapshot '
          'current=${currentTime.toIso8601String()} incoming=${incomingTime.toIso8601String()} '
          'source=${fromWebSocket ? 'websocket' : 'rest'}',
        );
        return;
      }
    }
    _liveTempCart = snapshot;
    if (fromWebSocket) {
      debugPrint(
        'WS_CART_APPLIED session=${snapshot.sessionId} '
        'quantity=${snapshot.totalQuantity} updated_at=${incomingTime.toIso8601String()}',
      );
    }
    final trace = snapshot.latencyTrace;
    if (trace.isNotEmpty) {
      final appliedAt = DateTime.now().millisecondsSinceEpoch;
      debugPrint(
        'LATENCY_RECORD ${jsonEncode({...trace, 'cart_version': snapshot.cartVersion, 'flutter_applied_at_unix_ms': appliedAt, 'flutter_apply_ms': applyTimer.elapsedMicroseconds / 1000})}',
      );
      final broadcastAt = trace['websocket_broadcast_at_unix_ms'];
      final triggerAt =
          trace['physical_trigger_at_unix_ms'] ??
          trace['weight_event_created_at_unix_ms'];
      debugPrint(
        'LATENCY_TRACE event=${trace['event_id']} '
        'fusion_to_backend_ms=${trace['fusion_to_backend_ms']} '
        'backend_ms=${trace['backend_ms']} '
        'websocket_ms=${broadcastAt is num ? appliedAt - broadcastAt : 'unknown'} '
        'total_ms=${triggerAt is num ? appliedAt - triggerAt : 'unknown'} '
        'flutter_snapshot_applied_at_unix_ms=$appliedAt',
      );
    }
  }

  void _upsertSession(SessionModel session) {
    final index = _sessions.indexWhere((item) => item.id == session.id);
    if (index >= 0) {
      _sessions[index] = session;
    } else {
      _sessions.insert(0, session);
    }

    _sessions.sort((a, b) => b.createdAt.compareTo(a.createdAt));
  }

  Future<void> _refreshTelemetry({required bool silent}) async {
    final cabinetId = _currentSession?.cabinetId;

    try {
      if (cabinetId != null) {
        _liveTelemetry = await _repo.getLatestCabinetTelemetry(cabinetId);
      } else {
        _liveTelemetry = await _repo.getLatestCabinetTelemetryByCode(
          AppConstants.demoCabinetCode,
        );
      }
    } on AppException catch (e) {
      if (e.statusCode == 404) {
        _liveTelemetry = null;
      } else if (!silent) {
        _error = e.message;
      }
    }

    if (silent) {
      notifyListeners();
    }
  }

  Future<void> _refreshTempCart({required bool silent}) async {
    final sessionId = _currentSession?.id;
    if (sessionId == null) {
      _liveTempCart = null;
      if (silent) {
        notifyListeners();
      }
      return;
    }

    if (_hasRealtimeCart(sessionId)) return;

    try {
      final snapshot = await _repo.getLatestSessionTempCart(sessionId);
      _setLiveTempCartIfNewer(snapshot);
    } on AppException catch (e) {
      if (e.statusCode == 404) {
        if (_liveTempCart?.sessionId != sessionId) {
          _liveTempCart = null;
        }
      } else if (!silent) {
        _error = e.message;
      }
    }

    if (silent) {
      notifyListeners();
    }
  }

  void _setLoading(bool v) {
    _isLoading = v;
    notifyListeners();
  }
}
