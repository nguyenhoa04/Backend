import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';

import '../models/inventory_movement_model.dart';

class InventoryMovementRepository {
  InventoryMovementRepository({required ApiClient api}) : _api = api;

  final ApiClient _api;

  Future<InventoryMovementPageModel> listMovements({
    String? cabinetId,
    String? movementType,
    String? search,
    DateTime? createdFrom,
    DateTime? createdTo,
    int offset = 0,
    int limit = 50,
  }) async {
    final response = await _api.get(
      ApiEndpoints.adminInventoryMovements,
      queryParameters: {
        'offset': offset,
        'limit': limit,
        if (cabinetId != null) 'cabinet_id': cabinetId,
        if (movementType != null) 'movement_type': movementType,
        if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
        if (createdFrom != null)
          'created_from': createdFrom.toUtc().toIso8601String(),
        if (createdTo != null)
          'created_to': createdTo.toUtc().toIso8601String(),
      },
    );
    return InventoryMovementPageModel.fromJson(
      response.data as Map<String, dynamic>,
    );
  }
}
