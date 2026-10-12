import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/sessions/data/models/cabinet_live_telemetry_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/open_cabinet_session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_balance_model.dart';

/// Shopping session API calls.
class SessionRepository {
  final ApiClient _api;

  SessionRepository({required ApiClient api}) : _api = api;

  Future<OpenCabinetSessionModel> openCabinet(String cabinetId) async {
    final res = await _api.post(
      ApiEndpoints.openSession,
      data: {'cabinet_id': cabinetId},
    );
    return OpenCabinetSessionModel.fromJson(res.data as Map<String, dynamic>);
  }

  /// POST /sessions/request-unlock — request a physical unlock after scanning
  /// the static cabinet QR. The Pi gateway picks up the authorized session.
  Future<SessionModel?> requestUnlock(String cabinetCode) async {
    await _api.post(
      ApiEndpoints.requestUnlock,
      data: {'cabinet_code': cabinetCode},
    );
    return getCurrentSession();
  }

  /// GET /sessions — list all sessions (the app filters by user client-side).
  Future<List<SessionModel>> listSessions({
    int offset = 0,
    int limit = 50,
  }) async {
    final res = await _api.get(
      ApiEndpoints.listSessions,
      queryParameters: {'offset': offset, 'limit': limit},
    );
    final data = res.data as Map<String, dynamic>;
    final items = data['items'] as List<dynamic>;
    return items
        .map((e) => SessionModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /sessions/me/current
  Future<SessionModel?> getCurrentSession() async {
    final res = await _api.get(ApiEndpoints.getCurrentSession);
    final data = res.data as Map<String, dynamic>;
    final session = data['session'];
    if (session == null) {
      return null;
    }
    return SessionModel.fromJson(session as Map<String, dynamic>);
  }

  /// GET /sessions/{sessionId}
  Future<SessionModel> getSessionById(String sessionId) async {
    final res = await _api.get(ApiEndpoints.getSessionById(sessionId));
    return SessionModel.fromJson(res.data as Map<String, dynamic>);
  }

  Future<CabinetLiveTelemetryModel> getLatestCabinetTelemetry(
    String cabinetId,
  ) async {
    final res = await _api.get(
      ApiEndpoints.getLatestCabinetTelemetry(cabinetId),
    );
    return CabinetLiveTelemetryModel.fromJson(res.data as Map<String, dynamic>);
  }

  Future<CabinetLiveTelemetryModel> getLatestCabinetTelemetryByCode(
    String cabinetCode,
  ) async {
    final res = await _api.get(
      ApiEndpoints.getLatestCabinetTelemetryByCode(cabinetCode),
    );
    return CabinetLiveTelemetryModel.fromJson(res.data as Map<String, dynamic>);
  }

  Future<LiveTempCartModel> getLatestSessionTempCart(String sessionId) async {
    final res = await _api.get(
      ApiEndpoints.getLatestSessionTempCart(sessionId),
    );
    return LiveTempCartModel.fromJson(res.data as Map<String, dynamic>);
  }

  Future<SessionLifecycleModel> getSessionLifecycle(String sessionId) async {
    final res = await _api.get(ApiEndpoints.getSessionLifecycle(sessionId));
    return SessionLifecycleModel.fromJson(res.data as Map<String, dynamic>);
  }

  Future<SessionBalanceModel> getSessionBalance(String sessionId) async {
    final res = await _api.get('/sessions/$sessionId/balance');
    return SessionBalanceModel.fromJson(res.data as Map<String, dynamic>);
  }
}
