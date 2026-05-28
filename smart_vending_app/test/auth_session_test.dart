import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';

void main() {
  test('AuthSession parses token pair and user', () {
    final session = AuthSession.fromJson({
      'access_token': 'access-token',
      'refresh_token': 'refresh-token',
      'expires_at': '2026-05-13T12:00:00Z',
      'user': {
        'id': 'user-1',
        'email': 'user@example.com',
        'full_name': 'Test User',
        'phone_number': null,
        'role': 'user',
        'status': 'active',
        'created_at': '2026-05-13T11:00:00Z',
        'updated_at': '2026-05-13T11:00:00Z',
      },
    });

    expect(session.accessToken, 'access-token');
    expect(session.refreshToken, 'refresh-token');
    expect(session.user.id, 'user-1');
    expect(session.user.email, 'user@example.com');
  });
}
