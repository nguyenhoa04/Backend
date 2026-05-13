import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/qr_access/data/models/qr_token_model.dart';

/// QR access token API calls.
class QrAccessRepository {
  final ApiClient _api;

  QrAccessRepository({required ApiClient api}) : _api = api;

  /// POST /qr-access/generate — create a single-use QR token.
  Future<QrTokenModel> generateToken({
    required String userId,
    required String cabinetCode,
    required String idempotencyKey,
  }) async {
    final res = await _api.post(
      ApiEndpoints.generateQrToken,
      data: {'user_id': userId, 'cabinet_code': cabinetCode},
      headers: {'Idempotency-Key': idempotencyKey},
    );
    return QrTokenModel.fromJson(res.data as Map<String, dynamic>);
  }

  /// GET /qr-access/{token} — look up token current state.
  Future<QrTokenModel> getToken(String token) async {
    final res = await _api.get(ApiEndpoints.getQrToken(token));
    return QrTokenModel.fromJson(res.data as Map<String, dynamic>);
  }

  /// POST /qr-access/validate — validate a token without consuming it.
  Future<QrTokenModel> validateToken({
    required String token,
    required String cabinetCode,
  }) async {
    final res = await _api.post(
      ApiEndpoints.validateQrToken,
      data: {'token': token, 'cabinet_code': cabinetCode},
    );
    // The validate endpoint returns { valid, message, token_data }.
    final data = res.data as Map<String, dynamic>;
    return QrTokenModel.fromJson(data['token_data'] as Map<String, dynamic>);
  }
}
