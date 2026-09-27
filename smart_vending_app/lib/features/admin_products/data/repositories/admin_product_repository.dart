import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';

import '../models/admin_product_model.dart';

class AdminProductListResult {
  const AdminProductListResult({required this.items, required this.total});

  final List<AdminProductModel> items;
  final int total;
}

class AdminProductRepository {
  AdminProductRepository({required ApiClient api}) : _api = api;

  final ApiClient _api;

  Future<AdminProductListResult> listProducts({
    String? search,
    bool? isActive,
    int offset = 0,
    int limit = 100,
  }) async {
    final response = await _api.get(
      ApiEndpoints.adminProducts,
      queryParameters: {
        'offset': offset,
        'limit': limit,
        if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
        if (isActive != null) 'is_active': isActive,
      },
    );
    final data = response.data as Map<String, dynamic>;
    final rawItems = data['items'] as List<dynamic>? ?? [];
    return AdminProductListResult(
      items: rawItems
          .map(
            (item) => AdminProductModel.fromJson(item as Map<String, dynamic>),
          )
          .toList(),
      total: data['total'] as int? ?? rawItems.length,
    );
  }

  Future<AdminProductModel> getProduct(String productId) async {
    final response = await _api.get(ApiEndpoints.adminProduct(productId));
    return AdminProductModel.fromJson(response.data as Map<String, dynamic>);
  }

  Future<AdminProductModel> createProduct(Map<String, dynamic> payload) async {
    final response = await _api.post(ApiEndpoints.adminProducts, data: payload);
    return AdminProductModel.fromJson(response.data as Map<String, dynamic>);
  }

  Future<AdminProductModel> updateProduct(
    String productId,
    Map<String, dynamic> payload,
  ) async {
    final response = await _api.patch(
      ApiEndpoints.adminProduct(productId),
      data: payload,
    );
    return AdminProductModel.fromJson(response.data as Map<String, dynamic>);
  }
}
