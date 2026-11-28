import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/registration_terms_controller.dart';
import 'auth_backend_contract_live_test.dart'
    show ContractTokens, ContractBackend;

void main() {
  final url = Platform.environment['ACADEMIC_DEMO_E2E_URL'];
  test(
    'Disposable academic Backend HTTP: Flutter signup/login and separate acknowledgements',
    () async {
      final uri = Uri.parse(url!);
      expect(uri.host, '127.0.0.1');
      expect(
        uri.port,
        isNot(18000),
        reason: 'Never mutate the operator runtime',
      );
      final tokens = ContractTokens();
      final api = ApiClient(
        tokenStorage: tokens,
        backendConfigStorage: ContractBackend(url),
      );
      final marker = (await api.get('/_test/academic-demo-contract')).data;
      expect(marker['test_only'], isTrue);
      expect(marker['finance_enabled'], isFalse);
      expect(
        marker['instance_id'],
        Platform.environment['ACADEMIC_DEMO_E2E_INSTANCE'],
      );
      final controller = RegistrationTermsController(api);
      try {
        await controller.load();
        expect(controller.isDemo, isTrue);
        expect(controller.instanceId, marker['instance_id']);
        expect(controller.ready, isFalse);
        expect(controller.evidence, isNull);
        for (final purpose in ['terms', 'privacy', 'purchase']) {
          controller.markRead(purpose, controller.documents[purpose]!.hash);
          controller.choose(purpose, true);
        }
        expect(controller.ready, isTrue);
        expect(controller.researchChecked, isFalse);
        final auth = AuthRepository(api: api);
        final session = await auth.register(
          email: 'academic-contract@example.com',
          fullName: 'TEST Academic Demo',
          password: 'TEST_ONLY_PASSWORD_123',
          demoAcknowledgements: controller.demoAcknowledgements,
        );
        final login = await auth.login(
          email: 'academic-contract@example.com',
          password: 'TEST_ONLY_PASSWORD_123',
        );
        expect(login.user.id, session.user.id);
        tokens.access = login.accessToken;
        expect((await auth.getCurrentUser()).id, session.user.id);
        expect(
          (await api.get('/account-terms/history')).data['items'],
          isEmpty,
        );
        expect((await api.get('/terms/history')).data['items'], isEmpty);
        final history = (await api.get('/academic-demo/acknowledgements')).data;
        expect(history['legal_consent'], isFalse);
        expect(history['items'], hasLength(3));
        final accepted = (await api.get('/terms/acceptance')).data;
        expect(accepted['accepted'], isFalse);
        expect(accepted['demo_acknowledged'], isTrue);
      } finally {
        controller.dispose();
      }
    },
    skip: url == null
        ? 'Requires scripts/test_academic_demo_flutter_http.py with a disposable test database'
        : false,
  );
}
