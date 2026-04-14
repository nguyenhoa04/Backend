import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';

/// Handles all user/auth‑related API calls.
class AuthRepository {
  final ApiClient _api;

  AuthRepository({required ApiClient api}) : _api = api;

  /// POST /users/login — returns the authenticated user.
  Future<UserModel> login({
    required String email,
    required String password,
  }) async {
    final response = await _api.post(
      ApiEndpoints.loginUser,
      data: {'email': email, 'password': password},
    );
    return UserModel.fromJson(response.data as Map<String, dynamic>);
  }

  /// POST /users — register a new user account.
  Future<UserModel> register({
    required String email,
    required String fullName,
    required String password,
    String? phoneNumber,
  }) async {
    final response = await _api.post(
      ApiEndpoints.createUser,
      data: {
        'email': email,
        'full_name': fullName,
        'password': password,
        if (phoneNumber != null) 'phone_number': phoneNumber,
      },
    );
    return UserModel.fromJson(response.data as Map<String, dynamic>);
  }

  /// GET /users/{userId} — fetch user profile.
  Future<UserModel> getUserById(String userId) async {
    final response = await _api.get(ApiEndpoints.getUserById(userId));
    return UserModel.fromJson(response.data as Map<String, dynamic>);
  }
}
