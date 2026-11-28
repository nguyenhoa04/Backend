import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/api_error_parser.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:smart_vending_app/features/auth/presentation/screens/login_screen.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'helpers/debt_fakes.dart';
import 'helpers/registration_fakes.dart';
import 'debt_management_test.dart' show ConsentAuth;
import 'terms_integrity_test.dart' show IntegrityRepository;
import 'registration_consent_restoration_test.dart'
    show registration, reveal, tick, choice, create, accountFixture;

void main() {
  testWidgets(
    'Preview rejects invalid fields locally and allows corrected identity signup without legal proof',
    (tester) async {
      final accounts = accountFixture(
        registrationFixture(mode: 'draft', includePrivacy: true),
      );
      final auth = ConsentAuth();
      await registration(
        tester,
        accounts,
        DebtProvider(repository: IntegrityRepository()..approved = false),
        auth,
      );
      expect(find.byType(Checkbox), findsNWidgets(4));
      expect(tester.widget<Checkbox>(choice('purchase')).onChanged, isNull);
      expect(tester.widget<Checkbox>(choice('research')).value, isFalse);
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'A');
      await tester.enterText(fields.at(1), 'demo@');
      await tester.enterText(fields.at(2), '1' * 21);
      await tester.enterText(fields.at(3), 'p' * 129);
      await tick(tester, 'terms');
      await tick(tester, 'privacy');
      await reveal(tester, create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(auth.registerCalls, 0);
      for (final message in [
        'Họ và tên cần ít nhất 2 ký tự',
        'Vui lòng nhập email hợp lệ, ví dụ ten@tenmien.com',
        'Số điện thoại không được quá 20 ký tự',
        'Mật khẩu không được quá 128 ký tự',
      ]) {
        expect(find.text(message), findsOneWidget);
      }
      await tester.enterText(fields.at(0), 'A' * 256);
      await tester.enterText(fields.at(3), '😀' * 4);
      await reveal(tester, create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(auth.registerCalls, 0);
      expect(find.text('Họ và tên không được quá 255 ký tự'), findsOneWidget);
      expect(find.text('Mật khẩu cần ít nhất 8 ký tự'), findsOneWidget);
      await tester.enterText(fields.at(0), 'Demo User');
      await tester.enterText(fields.at(1), 'demo@example.com');
      await tester.enterText(fields.at(2), '');
      await tester.enterText(fields.at(3), 'StrongPass123');
      await reveal(tester, create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(auth.registerCalls, 1);
      expect(auth.registeredAccountConsents, isNull);
      expect(auth.registeredVersion, isNull);
      expect(auth.registeredHash, isNull);
      expect(tester.widget<Checkbox>(choice('purchase')).value, isFalse);
    },
  );

  testWidgets(
    'Backend-only email rejection is readable and preserves four independent choices',
    (tester) async {
      final api = RecordingApi()
        ..respond = (path, _, _) async {
          final options = RequestOptions(path: path);
          throw ApiErrorParser.parse(
            DioException(
              requestOptions: options,
              type: DioExceptionType.badResponse,
              response: Response(
                requestOptions: options,
                statusCode: 422,
                data: {
                  'error': {
                    'code': 'validation_error',
                    'message': 'Request validation failed.',
                    'details': [
                      {
                        'loc': ['body', 'email'],
                        'type': 'value_error',
                        'input': 'private-email',
                      },
                    ],
                  },
                },
              ),
            ),
          );
        };
      final auth = AuthProvider(
        authRepo: AuthRepository(api: api),
        tokenStorage: TokenStorage(),
      );
      final accounts = registrationController(mode: 'active');
      await registration(
        tester,
        accounts,
        DebtProvider(repository: FakeDebtRepository()),
        auth,
      );
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'Demo User');
      await tester.enterText(fields.at(1), 'demo@example.invalid');
      await tester.enterText(fields.at(3), 'StrongPass123');
      for (final purpose in ['terms', 'privacy', 'purchase']) {
        await tick(tester, purpose);
      }
      await reveal(tester, create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(
        api.calls.where((call) => call.path == '/auth/register'),
        hasLength(1),
      );
      expect(
        find.text(
          'Email không hợp lệ. Vui lòng nhập địa chỉ dạng ten@tenmien.com.',
        ),
        findsOneWidget,
      );
      expect(find.text('Request validation failed.'), findsNothing);
      expect(auth.isLoading, isFalse);
      for (final purpose in ['terms', 'privacy', 'purchase']) {
        expect(tester.widget<Checkbox>(choice(purpose)).value, isTrue);
      }
      expect(tester.widget<Checkbox>(choice('research')).value, isFalse);
      final payload = api.calls.last.data as Map;
      expect(payload['account_consents'], containsPair('generation', 1));
      expect(
        (payload['account_consents'] as Map).containsKey('research'),
        isFalse,
      );
      expect(payload['terms_version'], 'terms-v1');
    },
  );

  testWidgets(
    'Login shows Vietnamese authentication failure without creating consent',
    (tester) async {
      final api = RecordingApi()
        ..respond = (path, _, _) async {
          final options = RequestOptions(path: path);
          throw ApiErrorParser.parse(
            DioException(
              requestOptions: options,
              type: DioExceptionType.badResponse,
              response: Response(requestOptions: options, statusCode: 401),
            ),
          );
        };
      final auth = AuthProvider(
        authRepo: AuthRepository(api: api),
        tokenStorage: TokenStorage(),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authProvider.overrideWith((_) => auth),
            registrationTermsProvider.overrideWith(
              (_) => registrationController(),
            ),
            debtProvider.overrideWith(
              (_) => DebtProvider(repository: FakeDebtRepository()),
            ),
          ],
          child: const MaterialApp(home: LoginScreen()),
        ),
      );
      await tester.pumpAndSettle();
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'demo@example.com');
      await tester.enterText(fields.at(1), 'WrongPass123');
      final button = find.widgetWithText(ElevatedButton, 'Đăng nhập');
      await reveal(tester, button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(
        find.text('Email hoặc mật khẩu không đúng. Vui lòng kiểm tra lại.'),
        findsOneWidget,
      );
      expect(api.calls.single.path, '/auth/login');
      expect(auth.isLoggedIn, isFalse);
    },
  );
}
