import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';

class AuthSession {
  final String accessToken;
  final String refreshToken;
  final DateTime expiresAt;
  final UserModel user;

  const AuthSession({
    required this.accessToken,
    required this.refreshToken,
    required this.expiresAt,
    required this.user,
  });

  factory AuthSession.fromJson(Map<String, dynamic> json) {
    return AuthSession(
      accessToken: json['access_token'] as String,
      refreshToken: json['refresh_token'] as String,
      expiresAt: DateTime.parse(json['expires_at'] as String),
      user: UserModel.fromJson(json['user'] as Map<String, dynamic>),
    );
  }
}

/// Handles all auth-related API calls.
class AuthRepository {
  final ApiClient _api;

  AuthRepository({required ApiClient api}) : _api = api;

  /// POST /auth/login — returns JWT token pair and current user.
  Future<AuthSession> login({
    required String email,
    required String password,
  }) async {
    final response = await _api.post(
      ApiEndpoints.authLogin,
      data: {'email': email, 'password': password},
    );
    return AuthSession.fromJson(response.data as Map<String, dynamic>);
  }

  /// POST /auth/register — create user and return JWT token pair.
  Future<AuthSession> register({
    required String email,
    required String fullName,
    required String password,
    String? phoneNumber,
    Map<String, dynamic>? accountConsents,
    Map<String, dynamic>? demoAcknowledgements,
    String? termsVersion,
    String? displayedContentHash,
  }) async {
    final response = await _api.post(
      ApiEndpoints.authRegister,
      data: {
        'email': email,
        'full_name': fullName,
        'password': password,
        if (phoneNumber != null) 'phone_number': phoneNumber,
        if (demoAcknowledgements != null)
          'demo_acknowledgements': demoAcknowledgements,
        if (accountConsents != null) 'account_consents': accountConsents,
        if (termsVersion != null) 'terms_version': termsVersion,
        if (displayedContentHash != null)
          'displayed_content_hash': displayedContentHash,
      },
    );
    return AuthSession.fromJson(response.data as Map<String, dynamic>);
  }

  /// GET /auth/me — fetch current user using bearer token.
  Future<UserModel> getCurrentUser() async {
    final response = await _api.get(ApiEndpoints.authMe);
    final data = response.data as Map<String, dynamic>;
    return UserModel.fromJson(data['user'] as Map<String, dynamic>);
  }

  /// POST /auth/logout — revoke the refresh token.
  Future<void> logout(String refreshToken) async {
    await _api.post(
      ApiEndpoints.authLogout,
      data: {'refresh_token': refreshToken},
    );
  }
}
