import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';

import '../models/registration_qr_validation_model.dart';

class RegistrationQrRepository {
  final ApiClient _api;

  RegistrationQrRepository({required ApiClient api}) : _api = api;

  Future<RegistrationQrValidationModel> validateRegistrationQr({
    required String token,
    String? cabinetCode,
  }) async {
    final response = await _api.post(
      ApiEndpoints.validateRegistrationQr,
      data: {
        'token': token,
        if (cabinetCode != null && cabinetCode.isNotEmpty)
          'cabinet_code': cabinetCode,
      },
    );

    return RegistrationQrValidationModel.fromJson(
      response.data as Map<String, dynamic>,
    );
  }
}
