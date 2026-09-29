import 'dart:async';

import 'package:flutter/material.dart';

import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/sessions/data/repositories/session_repository.dart';

/// Shopping session state.
class SessionProvider extends ChangeNotifier {
  final SessionRepository _repo;

  SessionProvider({required SessionRepository repo}) : _repo = repo;

  List<SessionModel> _sessions = [];
  SessionModel? _currentSession;
  bool _isLoading = false;
  bool _isRefreshing = false;
  bool _hasLoaded = false;
  String? _error;
  Timer? _pollTimer;
  String? _pollingUserId;
  bool _isPollInFlight = false;

  List<SessionModel> get sessions => _sessions;
  SessionModel? get currentSession => _currentSession;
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

  Future<void> loadSessions({String? userId, bool silent = false}) async {
    if (silent) {
      _isRefreshing = true;
      notifyListeners();
    } else {
      _setLoading(true);
      _error = null;
    }

    try {
      final all = await _repo.listSessions();
      _sessions = userId != null
          ? all.where((s) => s.userId == userId).toList()
          : all;
      _sessions.sort((a, b) => b.createdAt.compareTo(a.createdAt));
      _syncCurrentSession();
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
    notifyListeners();
  }

  void mergeSession(SessionModel session, {bool select = true}) {
    _upsertSession(session);
    if (select) {
      _currentSession = session;
    }
    _hasLoaded = true;
    notifyListeners();
  }

  Future<void> refresh({String? userId}) async {
    await loadSessions(userId: userId, silent: true);

    if (_currentSession != null) {
      await loadSession(_currentSession!.id, silent: true);
    }
  }

  void startPolling({
    required String userId,
    Duration interval = const Duration(seconds: 5),
  }) {
    _pollingUserId = userId;
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(interval, (_) async {
      // Skip this tick if the previous poll is still waiting on the network.
      if (_isPollInFlight) return;
      _isPollInFlight = true;
      try {
        await loadSessions(userId: _pollingUserId, silent: true);

        if (_currentSession != null) {
          await loadSession(_currentSession!.id, silent: true);
        }
      } finally {
        _isPollInFlight = false;
      }
    });
  }

  void stopPolling() {
    _pollTimer?.cancel();
    _pollTimer = null;
  }

  void clear() {
    stopPolling();
    _sessions = [];
    _currentSession = null;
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

  void _upsertSession(SessionModel session) {
    final index = _sessions.indexWhere((item) => item.id == session.id);
    if (index >= 0) {
      _sessions[index] = session;
    } else {
      _sessions.insert(0, session);
    }

    _sessions.sort((a, b) => b.createdAt.compareTo(a.createdAt));
  }

  void _setLoading(bool v) {
    _isLoading = v;
    notifyListeners();
  }
}
