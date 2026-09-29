import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';

/// Shopping session API calls.
class SessionRepository {
  final ApiClient _api;

  SessionRepository({required ApiClient api}) : _api = api;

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

  /// GET /sessions/{sessionId}
  Future<SessionModel> getSessionById(String sessionId) async {
    final res = await _api.get(ApiEndpoints.getSessionById(sessionId));
    return SessionModel.fromJson(res.data as Map<String, dynamic>);
  }
}
