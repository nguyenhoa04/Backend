import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';

import '../models/admin_cabinet_model.dart';
import '../models/cabinet_inventory_model.dart';
import '../models/cabinet_refill_log_model.dart';
import '../models/cabinet_refill_response_model.dart';

class AdminInventoryRepository {
  final ApiClient _api;

  AdminInventoryRepository({required ApiClient api}) : _api = api;

  Future<List<AdminCabinetModel>> listCabinets({
    int offset = 0,
    int limit = 100,
  }) async {
    final response = await _api.get(
      ApiEndpoints.listCabinets,
      queryParameters: {'offset': offset, 'limit': limit},
    );
    final data = response.data as Map<String, dynamic>;
    final items = data['items'] as List<dynamic>? ?? [];
    return items
        .map((item) => AdminCabinetModel.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<CabinetInventoryModel> getCabinetInventory(String cabinetId) async {
    final response = await _api.get(
      ApiEndpoints.getAdminCabinetInventory(cabinetId),
    );
    return CabinetInventoryModel.fromJson(
      response.data as Map<String, dynamic>,
    );
  }

  Future<CabinetRefillResponseModel> refillCabinet({
    required String cabinetId,
    required List<Map<String, dynamic>> items,
    String? note,
  }) async {
    final response = await _api.post(
      ApiEndpoints.refillAdminCabinet(cabinetId),
      data: {
        'items': items,
        if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      },
    );
    return CabinetRefillResponseModel.fromJson(
      response.data as Map<String, dynamic>,
    );
  }

  Future<List<CabinetRefillLogModel>> getCabinetRefillLogs(
    String cabinetId, {
    int offset = 0,
    int limit = 50,
  }) async {
    final response = await _api.get(
      ApiEndpoints.getAdminCabinetRefillLogs(cabinetId),
      queryParameters: {'offset': offset, 'limit': limit},
    );
    final data = response.data as Map<String, dynamic>;
    final items = data['items'] as List<dynamic>? ?? [];
    return items
        .map(
          (item) =>
              CabinetRefillLogModel.fromJson(item as Map<String, dynamic>),
        )
        .toList();
  }
}
