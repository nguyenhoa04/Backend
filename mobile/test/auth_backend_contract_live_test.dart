import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/registration_terms_controller.dart';
import 'package:smart_vending_app/features/debt/data/repositories/debt_repository.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';

class ContractTokens extends TokenStorage {
  String? access;
  @override
  Future<String?> getAccessToken() async => access;
}

class ContractBackend extends BackendConfigStorage {
  final String url;
  ContractBackend(this.url);
  @override
  Future<String> getBaseUrl() async => url;
}

void main() {
  final url = Platform.environment['REGISTRATION_E2E_URL'];
  test(
    'Disposable real Backend: preview signup/login, field errors and zero legal evidence',
    () async {
      final uri = Uri.parse(url!);
      expect(uri.host, '127.0.0.1');
      expect(
        uri.port,
        isNot(18000),
        reason: 'Never target the operator runtime',
      );
      final tokens = ContractTokens();
      final api = ApiClient(
        tokenStorage: tokens,
        backendConfigStorage: ContractBackend(url),
      );
      final marker = await api.get('/_test/registration-contract');
      expect(marker.data, {
        'test_only': true,
        'draft_only': true,
        'finance_enabled': false,
      });
      final accounts = RegistrationTermsController(api);
      final purchase = DebtProvider(repository: DebtRepository(api: api));
      try {
        await accounts.load();
        await purchase.loadTerms();
        expect(accounts.isDraft, isTrue);
        expect(purchase.terms!.isApproved, isFalse);
        expect(purchase.terms!.requiredForPurchase, isFalse);
        expect(purchase.contentVerified, isFalse);
        accounts.choose('terms', true);
        accounts.choose('privacy', true);
        expect(accounts.ready, isTrue);
        expect(accounts.evidence, isNull);
        expect(accounts.researchChecked, isFalse);
        final auth = AuthRepository(api: api);
        const password = 'TEST_PASSWORD_SENTINEL_123';
        await expectLater(
          auth.register(
            email: 'contract@example.com',
            fullName: 'A',
            password: password,
          ),
          throwsA(
            isA<ApiException>()
                .having((e) => e.statusCode, 'status', 422)
                .having(
                  (e) => e.message,
                  'message',
                  contains('Họ và tên cần ít nhất 2 ký tự'),
                ),
          ),
        );
        await expectLater(
          auth.register(
            email: 'contract@example.com',
            fullName: 'TEST User',
            password: 'X' * 129,
          ),
          throwsA(
            isA<ApiException>().having(
              (e) => e.message,
              'message',
              contains('Mật khẩu không được quá 128 ký tự'),
            ),
          ),
        );
        final session = await auth.register(
          email: 'contract@example.com',
          fullName: 'TEST User',
          password: password,
          accountConsents: accounts.evidence,
        );
        expect(session.user.email, 'contract@example.com');
        final loggedIn = await auth.login(
          email: 'contract@example.com',
          password: password,
        );
        expect(loggedIn.user.id, session.user.id);
        tokens.access = loggedIn.accessToken;
        expect((await auth.getCurrentUser()).id, session.user.id);
        await expectLater(
          auth.login(email: 'contract@example.com', password: 'WrongPass123'),
          throwsA(
            isA<UnauthorizedException>().having(
              (e) => e.message,
              'message',
              contains('Email hoặc mật khẩu không đúng'),
            ),
          ),
        );
        expect(
          (await api.get('/account-terms/history')).data['items'],
          isEmpty,
        );
        expect((await api.get('/terms/history')).data['items'], isEmpty);
      } finally {
        accounts.dispose();
        purchase.dispose();
      }
    },
    skip: url == null
        ? 'Requires disposable registration HTTP harness, never the operator database'
        : false,
  );
}
