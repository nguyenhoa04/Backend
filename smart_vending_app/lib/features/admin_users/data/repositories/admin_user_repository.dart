import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';

class AdminUserListResult {
  const AdminUserListResult({required this.items, required this.total});

  final List<UserModel> items;
  final int total;
}

class AdminUserRepository {
  AdminUserRepository({required ApiClient api}) : _api = api;

  final ApiClient _api;

  Future<AdminUserListResult> listUsers({
    String? search,
    String? role,
    String? status,
    int offset = 0,
    int limit = 100,
  }) async {
    final response = await _api.get(
      ApiEndpoints.adminUsers,
      queryParameters: {
        'offset': offset,
        'limit': limit,
        if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
        if (role != null) 'role': role,
        if (status != null) 'status': status,
      },
    );
    final data = response.data as Map<String, dynamic>;
    final rawItems = data['items'] as List<dynamic>? ?? [];
    return AdminUserListResult(
      items: rawItems
          .map((item) => UserModel.fromJson(item as Map<String, dynamic>))
          .toList(),
      total: data['total'] as int? ?? rawItems.length,
    );
  }

  Future<UserModel> getUser(String userId) async {
    final response = await _api.get(ApiEndpoints.adminUser(userId));
    return UserModel.fromJson(response.data as Map<String, dynamic>);
  }

  Future<UserModel> createUser(Map<String, dynamic> payload) async {
    final response = await _api.post(ApiEndpoints.adminUsers, data: payload);
    return UserModel.fromJson(response.data as Map<String, dynamic>);
  }

  Future<UserModel> updateUser(
    String userId,
    Map<String, dynamic> payload,
  ) async {
    final response = await _api.patch(
      ApiEndpoints.adminUser(userId),
      data: payload,
    );
    return UserModel.fromJson(response.data as Map<String, dynamic>);
  }
}
