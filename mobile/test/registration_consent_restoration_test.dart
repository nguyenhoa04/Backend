import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:crypto/crypto.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/app/theme/sv_tokens.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/registration_terms_controller.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:smart_vending_app/features/auth/presentation/screens/login_screen.dart';
import 'package:smart_vending_app/features/auth/presentation/widgets/registration_terms_panel.dart';
import 'package:smart_vending_app/features/debt/data/models/debt_models.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'debt_management_test.dart' show ConsentAuth;
import 'helpers/debt_fakes.dart';
import 'helpers/registration_fakes.dart';
import 'terms_integrity_test.dart' show IntegrityRepository;

Finder choice(String purpose) =>
    find.byKey(ValueKey('registration-$purpose-checkbox'));
Finder get create => find.widgetWithText(ElevatedButton, 'Tạo tài khoản');

Future<void> reveal(WidgetTester tester, Finder finder) async {
  FocusManager.instance.primaryFocus?.unfocus();
  tester.testTextInput.hide();
  await tester.pumpAndSettle();
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
}

Future<void> tick(WidgetTester tester, String purpose) async {
  await reveal(tester, choice(purpose));
  await tester.tap(choice(purpose));
  await tester.pumpAndSettle();
}

Future<void> registration(
  WidgetTester tester,
  RegistrationTermsController accounts,
  DebtProvider purchase,
  AuthProvider auth, {
  double width = 390,
  double scale = 1,
  Brightness brightness = Brightness.light,
}) async {
  tester.view.physicalSize = Size(width, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authProvider.overrideWith((_) => auth),
        registrationTermsProvider.overrideWith((_) => accounts),
        debtProvider.overrideWith((_) => purchase),
      ],
      child: MaterialApp(
        theme: ThemeData(brightness: brightness),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(scale)),
          child: child!,
        ),
        home: const LoginScreen(initialRegisterMode: true),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

RegistrationTermsController accountFixture(Map<String, dynamic> data) =>
    RegistrationTermsController(
      RecordingApi()..respond = (_, _, _) async => data,
    );

class RequiredPurchaseRepository extends IntegrityRepository {
  @override
  Future<PurchaseTerms> currentTerms() => approved
      ? super.currentTerms()
      : Future.value(
          const PurchaseTerms(
            version: 'required-but-unapproved',
            requiredForPurchase: true,
          ),
        );
}

void main() {
  for (final purpose in ['terms', 'privacy']) {
    testWidgets(
      'Pinned $purpose draft renders verified source at 320px and 1.5x',
      (tester) async {
        final legal = Directory('../docs/legal');
        final manifest =
            jsonDecode(
                  File('${legal.path}/draft-manifest.json').readAsStringSync(),
                )
                as Map<String, dynamic>;
        const files = {
          'terms': 'terms-of-use-v1.1-draft.md',
          'summary': 'terms-registration-summary-v1.1-draft.md',
          'privacy': 'privacy-policy-v1.0-draft.md',
        };
        final documents = {
          for (final entry in files.entries)
            entry.key: {
              'status': 'DRAFT',
              'version': entry.key == 'privacy' ? '1.0-draft' : '1.1-draft',
              'document_sha256': manifest[entry.value],
              'content': File(
                '${legal.path}/${entry.value}',
              ).readAsStringSync(),
            },
        };
        final accounts = accountFixture({
          'mode': 'draft',
          'generation': 0,
          'registration_required': false,
          'documents': documents,
        });
        await registration(
          tester,
          accounts,
          DebtProvider(repository: IntegrityRepository()..approved = false),
          ConsentAuth(),
          width: 320,
          scale: 1.5,
          brightness: Brightness.dark,
        );
        final button = find.byKey(ValueKey('open-registration-$purpose'));
        await reveal(tester, button);
        expect(tester.widget<OutlinedButton>(button).onPressed, isNotNull);
        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(find.byType(Markdown), findsOneWidget);
        expect(
          tester.widget<Markdown>(find.byType(Markdown)).data,
          documents[purpose]!['content'],
        );
        expect(find.text('DỰ THẢO — CHƯA CÓ HIỆU LỰC'), findsWidgets);
        expect(accounts.evidence, isNull);
        expect(tester.takeException(), isNull);
        await tester.tap(
          find.byKey(const ValueKey('close-registration-document')),
        );
        await tester.pumpAndSettle();
        expect(find.byType(Markdown), findsNothing);
      },
    );
  }

  test(
    'Account choices, optional research and purchase evidence stay separate',
    () async {
      final accounts = registrationController(mode: 'active');
      await accounts.load();
      expect(accounts.ready, isFalse);
      expect(accounts.researchChecked, isFalse);
      accounts.choose('terms', true);
      expect(accounts.ready, isFalse);
      accounts.choose('privacy', true);
      expect(accounts.ready, isTrue);
      expect(
        accounts.evidence!.keys,
        containsAll(['generation', 'terms', 'privacy']),
      );
      expect(accounts.evidence!.containsKey('research'), isFalse);
      expect(accounts.evidence!.containsKey('purchase'), isFalse);
      accounts.choose('research', true);
      expect(accounts.evidence!.containsKey('research'), isTrue);
      accounts.choose('research', false);
      expect(accounts.ready, isTrue);
      accounts.dispose();
    },
  );

  test(
    'Draft choices never become legal evidence; version reload clears choices',
    () async {
      final data = registrationFixture(mode: 'draft', includePrivacy: true);
      final accounts = accountFixture(data);
      await accounts.load();
      accounts.choose('terms', true);
      accounts.choose('privacy', true);
      accounts.choose('research', true);
      expect(accounts.ready, isTrue);
      expect(accounts.evidence, isNull);
      expect(accounts.isDocumentApproved('terms'), isFalse);
      await accounts.load();
      expect(
        accounts.termsChecked ||
            accounts.privacyChecked ||
            accounts.researchChecked,
        isFalse,
      );
      accounts.dispose();
    },
  );

  test(
    '404 is unavailable server contract, never an integrity bypass or mode off',
    () async {
      final api = RecordingApi()
        ..respond = (_, _, _) async =>
            throw const ApiException(message: 'Not Found', statusCode: 404);
      final accounts = RegistrationTermsController(api);
      await accounts.load();
      expect(accounts.mode, 'unavailable');
      expect(accounts.ready, isFalse);
      expect(accounts.error, isNull);
      expect(
        accounts.availabilityMessage,
        contains('chưa được máy chủ cung cấp'),
      );
      expect(accounts.evidence, isNull);
      accounts.dispose();
    },
  );

  test(
    'Unapproved server policy is unavailable and never enables registration',
    () async {
      final api = RecordingApi()
        ..respond = (_, _, _) async => throw const ApiException(
          message:
              'Approved account terms and privacy policy must be activated first.',
          errorCode: 'ACCOUNT_POLICY_UNAVAILABLE',
          statusCode: 503,
        );
      final accounts = RegistrationTermsController(api);
      await accounts.load();
      expect(accounts.mode, 'unavailable');
      expect(accounts.availabilityMessage, contains('đang chờ phê duyệt'));
      expect(accounts.error, isNull);
      for (final purpose in ['terms', 'privacy', 'research']) {
        accounts.choose(purpose, true);
        expect(accounts.canChoose(purpose), isFalse);
      }
      expect(accounts.ready, isFalse);
      expect(accounts.evidence, isNull);
      accounts.dispose();
    },
  );

  for (final purpose in ['terms', 'privacy', 'summary']) {
    test('Tampered $purpose bytes block required account consent', () async {
      final data = registrationFixture();
      (data['documents'][purpose] as Map<String, dynamic>)['content'] +=
          ' changed';
      final accounts = accountFixture(data);
      await accounts.load();
      expect(accounts.mode, 'error');
      expect(accounts.ready, isFalse);
      expect(accounts.evidence, isNull);
      accounts.dispose();
    });
  }

  test(
    'Invalid optional research does not block validated mandatory documents',
    () async {
      final data = registrationFixture();
      data['documents']['research']['content'] += ' changed';
      final accounts = accountFixture(data);
      await accounts.load();
      accounts.choose('terms', true);
      accounts.choose('privacy', true);
      expect(accounts.ready, isTrue);
      expect(accounts.canChoose('research'), isFalse);
      accounts.choose('research', true);
      expect(accounts.researchChecked, isFalse);
      expect(accounts.evidence!.containsKey('research'), isFalse);
      accounts.dispose();
    },
  );

  for (final status in [null, 'DRAFT']) {
    testWidgets('Missing or unapproved Privacy $status blocks CTA', (
      tester,
    ) async {
      final accounts = accountFixture(
        registrationFixture(
          includePrivacy: status != null,
          privacyStatus: status,
        ),
      );
      final repo = FakeDebtRepository();
      final auth = ConsentAuth();
      await registration(
        tester,
        accounts,
        DebtProvider(repository: repo),
        auth,
      );
      await tick(tester, 'terms');
      await tick(tester, 'purchase');
      expect(tester.widget<Checkbox>(choice('privacy')).onChanged, isNull);
      expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
      final privacyButton = find.byKey(
        const ValueKey('open-registration-privacy'),
      );
      expect(tester.widget<OutlinedButton>(privacyButton).onPressed, isNull);
      expect(auth.registerCalls, 0);
    });
  }

  testWidgets('Loading documents cannot submit or select mandatory consents', (
    tester,
  ) async {
    final pending = Completer<Map<String, dynamic>>();
    final accounts = RegistrationTermsController(
      RecordingApi()..respond = (_, _, _) => pending.future,
    );
    final purchase = DebtProvider(repository: FakeDebtRepository());
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authProvider.overrideWith((_) => ConsentAuth()),
          registrationTermsProvider.overrideWith((_) => accounts),
          debtProvider.overrideWith((_) => purchase),
        ],
        child: const MaterialApp(home: LoginScreen(initialRegisterMode: true)),
      ),
    );
    await tester.pump();
    await tester.pump();
    expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
    expect(tester.widget<Checkbox>(choice('terms')).onChanged, isNull);
    pending.complete(registrationFixture());
    await tester.pumpAndSettle();
    expect(tester.widget<Checkbox>(choice('terms')).value, isFalse);
  });

  testWidgets(
    'Verified account consents and independent purchase checkbox gate submission',
    (tester) async {
      final accounts = registrationController(mode: 'active');
      final auth = ConsentAuth();
      final repo = FakeDebtRepository();
      final purchase = DebtProvider(repository: repo);
      await registration(tester, accounts, purchase, auth);
      expect(find.byType(Checkbox), findsNWidgets(4));
      expect(find.byType(RegistrationSummaryRow), findsNWidgets(5));
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'TEST User');
      await tester.enterText(fields.at(1), 'test@example.com');
      await tester.enterText(fields.at(3), 'test-password');
      await tick(tester, 'terms');
      await tick(tester, 'privacy');
      expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
      expect(tester.widget<Checkbox>(choice('purchase')).value, isFalse);
      await tick(tester, 'purchase');
      expect(tester.widget<Checkbox>(choice('research')).value, isFalse);
      expect(tester.widget<ElevatedButton>(create).onPressed, isNotNull);
      await reveal(tester, create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(auth.registerCalls, 1);
      expect(
        auth.registeredAccountConsents!.keys,
        containsAll(['terms', 'privacy']),
      );
      expect(auth.registeredAccountConsents!.containsKey('research'), isFalse);
      expect(auth.registeredVersion, 'terms-v1');
      expect(auth.registeredHash, fixtureTermsHash);
      await tick(tester, 'research');
      expect(tester.widget<Checkbox>(choice('purchase')).value, isTrue);
      repo.generation++;
      await purchase.loadTerms();
      await tester.pumpAndSettle();
      expect(tester.widget<Checkbox>(choice('purchase')).value, isFalse);
      expect(tester.widget<Checkbox>(choice('terms')).value, isTrue);
      expect(tester.widget<Checkbox>(choice('privacy')).value, isTrue);
      expect(tester.widget<Checkbox>(choice('research')).value, isTrue);
      expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
    },
  );

  for (final valid in [false, true]) {
    testWidgets(
      'Debt enabled blocks unapproved or invalid purchase document $valid',
      (tester) async {
        final repo = RequiredPurchaseRepository()
          ..approved = valid
          ..failContent = true;
        final accounts = registrationController(mode: 'active');
        final auth = ConsentAuth();
        await registration(
          tester,
          accounts,
          DebtProvider(repository: repo),
          auth,
        );
        await tick(tester, 'terms');
        await tick(tester, 'privacy');
        expect(tester.widget<Checkbox>(choice('purchase')).onChanged, isNull);
        expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
        expect(auth.registerCalls, 0);
      },
    );
  }

  testWidgets(
    'Modal links render verified content, close safely and never check a box',
    (tester) async {
      final accounts = registrationController(mode: 'active');
      await registration(
        tester,
        accounts,
        DebtProvider(repository: FakeDebtRepository()),
        ConsentAuth(),
      );
      for (final purpose in ['terms', 'privacy', 'purchase']) {
        final button = find.byKey(
          ValueKey(
            'open-registration-${purpose == 'terms' ? 'terms' : purpose}',
          ),
        );
        await reveal(tester, button);
        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('close-registration-document')),
          findsOneWidget,
        );
        if (purpose == 'purchase') {
          expect(
            find.byKey(const ValueKey('verified-purchase-text')),
            findsOneWidget,
          );
          expect(find.text(fixtureTermsText), findsOneWidget);
        } else {
          expect(find.byType(Markdown), findsOneWidget);
        }
        await tester.tap(
          find.byKey(const ValueKey('close-registration-document')),
        );
        await tester.pumpAndSettle();
        expect(tester.widget<Checkbox>(choice(purpose)).value, isFalse);
      }
      final row = find.byKey(const ValueKey('registration-consent-terms'));
      await reveal(tester, row);
      final link = find.descendant(
        of: row,
        matching: find.byWidgetPredicate(
          (w) =>
              w is RichText &&
              w.text.toPlainText().contains('Điều khoản sử dụng'),
        ),
      );
      // The link has a gesture recognizer; tapping outside it toggles the card.
      expect(
        tester.widget<RichText>(link.first).text.toPlainText(),
        contains('Điều khoản sử dụng'),
      );
      final textWidget = tester.widget<Text>(
        find.byKey(const ValueKey('registration-terms-label')),
      );
      final span = (textWidget.textSpan as TextSpan).children!
          .whereType<TextSpan>()
          .firstWhere((s) => s.text == 'Điều khoản sử dụng');
      expect(span.recognizer, isNotNull);
      final paragraph = tester.renderObject<RenderParagraph>(link.first);
      final label = paragraph.text.toPlainText();
      final start = label.indexOf('Điều khoản sử dụng');
      final box = paragraph
          .getBoxesForSelection(
            TextSelection(
              baseOffset: start,
              extentOffset: start + 'Điều khoản sử dụng'.length,
            ),
          )
          .first;
      await tester.tapAt(paragraph.localToGlobal(box.toRect().center));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('close-registration-document')),
        findsOneWidget,
      );
      await tester.tap(
        find.byKey(const ValueKey('close-registration-document')),
      );
      await tester.pumpAndSettle();
      expect(tester.widget<Checkbox>(choice('terms')).value, isFalse);
      await reveal(tester, row);
      final rect = tester.getRect(row);
      await tester.tapAt(Offset(rect.right - 6, rect.center.dy));
      await tester.pumpAndSettle();
      expect(tester.widget<Checkbox>(choice('terms')).value, isTrue);
    },
  );

  testWidgets(
    'Verified Markdown is formatted without changing its integrity buffer',
    (tester) async {
      final data = registrationFixture();
      const text = '# Điều khoản TEST\n\n**Nội dung đã xác minh**\n';
      data['documents']['terms']['content'] = text;
      data['documents']['terms']['document_sha256'] = sha256
          .convert(utf8.encode(text))
          .toString();
      final accounts = accountFixture(data);
      await registration(
        tester,
        accounts,
        DebtProvider(repository: FakeDebtRepository()),
        ConsentAuth(),
      );
      final button = find.byKey(const ValueKey('open-registration-terms'));
      await reveal(tester, button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(tester.widget<Markdown>(find.byType(Markdown)).data, text);
      expect(
        find.byWidgetPredicate(
          (w) =>
              w is SelectableText &&
              (w.data ?? w.textSpan?.toPlainText()) == 'Nội dung đã xác minh',
        ),
        findsOneWidget,
      );
      expect(find.text('# Điều khoản TEST'), findsNothing);
      expect(accounts.documents['terms']!.text, text);
      expect(accounts.termsChecked, isFalse);
      await tester.tap(
        find.byKey(const ValueKey('close-registration-document')),
      );
      await tester.pumpAndSettle();
    },
  );

  testWidgets(
    'Draft registration never submits account, research or purchase evidence',
    (tester) async {
      final accounts = accountFixture(
        registrationFixture(mode: 'draft', includePrivacy: true),
      );
      final repo = IntegrityRepository()..approved = false;
      final auth = ConsentAuth();
      await registration(
        tester,
        accounts,
        DebtProvider(repository: repo),
        auth,
      );
      expect(find.text('DỰ THẢO — CHƯA CÓ HIỆU LỰC'), findsOneWidget);
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'TEST Preview');
      await tester.enterText(fields.at(1), 'test@example.com');
      await tester.enterText(fields.at(3), 'test-password');
      await tick(tester, 'terms');
      await tick(tester, 'privacy');
      await tick(tester, 'research');
      expect(tester.widget<Checkbox>(choice('purchase')).onChanged, isNull);
      await reveal(tester, create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(auth.registerCalls, 1);
      expect(auth.registeredAccountConsents, isNull);
      expect(auth.registeredVersion, isNull);
      expect(auth.registeredHash, isNull);
    },
  );

  testWidgets(
    'Draft account preview cannot silently become effective debt acceptance',
    (tester) async {
      final accounts = accountFixture(
        registrationFixture(mode: 'draft', includePrivacy: true),
      );
      final auth = ConsentAuth();
      await registration(
        tester,
        accounts,
        DebtProvider(repository: FakeDebtRepository()),
        auth,
      );
      await tick(tester, 'terms');
      await tick(tester, 'privacy');
      expect(tester.widget<Checkbox>(choice('purchase')).onChanged, isNull);
      expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
      expect(auth.registerCalls, 0);
    },
  );

  for (final brightness in Brightness.values) {
    testWidgets(
      'Navy/mint registration at 320px, 1.5x in $brightness has no overflow',
      (tester) async {
        final accounts = registrationController(mode: 'active');
        await registration(
          tester,
          accounts,
          DebtProvider(repository: FakeDebtRepository()),
          ConsentAuth(),
          width: 320,
          scale: 1.5,
          brightness: brightness,
        );
        final context = tester.element(choice('terms'));
        expect(
          Theme.of(context).colorScheme.primary,
          brightness == Brightness.dark
              ? SvColors.dark.brand
              : SvColors.light.brand,
        );
        for (final purpose in ['terms', 'privacy', 'research', 'purchase']) {
          await tick(tester, purpose);
          expect(
            tester.getSize(choice(purpose)).width,
            greaterThanOrEqualTo(48),
          );
          expect(
            tester.getSize(choice(purpose)).height,
            greaterThanOrEqualTo(48),
          );
          expect(tester.takeException(), isNull);
        }
        await reveal(tester, create);
        expect(tester.takeException(), isNull);
      },
    );
  }
}
