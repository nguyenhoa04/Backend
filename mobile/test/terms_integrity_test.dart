import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:crypto/crypto.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/debt/data/models/debt_models.dart';
import 'package:smart_vending_app/features/debt/data/models/verified_terms_content.dart';
import 'package:smart_vending_app/features/debt/data/repositories/debt_repository.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'package:smart_vending_app/features/debt/presentation/screens/terms_screen.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/terms_consent.dart';
import 'helpers/debt_fakes.dart';
import 'helpers/registration_fakes.dart';
import 'debt_management_test.dart' show ConsentAuth;
import 'package:smart_vending_app/features/auth/presentation/screens/login_screen.dart';

PurchaseTerms fixture(String content, {int generation = 1}) => PurchaseTerms(
  version: 'TEST-FIXTURE-v1',
  documentId: 'TEST-FIXTURE-document',
  documentUrl: 'https://terms.invalid/test-fixture.txt',
  documentSha256: sha256.convert(utf8.encode(content)).toString(),
  contentEncoding: 'utf8-plain-text-v1',
  generation: generation,
  requiredForPurchase: true,
);

class DocumentAdapter implements HttpClientAdapter {
  final List<int> bytes;
  final String media;
  RequestOptions? request;
  DocumentAdapter(this.bytes, {this.media = 'text/plain; charset=utf-8'});
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? stream,
    Future<void>? cancelFuture,
  ) async {
    request = options;
    return ResponseBody.fromBytes(
      bytes,
      200,
      headers: {
        'content-type': [media],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

class IntegrityRepository extends FakeDebtRepository {
  bool approved = true;
  bool failContent = false;
  Completer<VerifiedTermsContent>? pending;
  String? submittedHash;
  @override
  Future<PurchaseTerms> currentTerms() async => approved
      ? super.currentTerms()
      : const PurchaseTerms(
          version: 'legacy-config-only',
          requiredForPurchase: false,
        );
  @override
  Future<VerifiedTermsContent> termsContent(PurchaseTerms terms) async {
    if (failContent) {
      throw const FormatException('TEST FIXTURE altered document');
    }
    return pending?.future ?? super.termsContent(terms);
  }

  @override
  Future<void> acceptTerms(
    String value, {
    required String displayedContentHash,
  }) async {
    submittedHash = displayedContentHash;
    await super.acceptTerms(value, displayedContentHash: displayedContentHash);
  }
}

void main() {
  test(
    'Exact UTF-8 hash matches Backend Vietnamese vector without normalization',
    () {
      const text = 'Điều khoản — TEST FIXTURE ONLY\n';
      final terms = fixture(text);
      final verified = VerifiedTermsContent.verify(terms, utf8.encode(text));
      expect(verified.text, text);
      // Digest generated independently with Python hashlib for the same bytes.
      expect(
        verified.calculatedHash,
        'c480f12358d3f872713aaa3dcd284198bd9ecc26db8d537f827707a24459fd1d',
      );
      expect(
        () => VerifiedTermsContent.verify(terms, utf8.encode('$text\n')),
        throwsFormatException,
      );
      expect(
        () => VerifiedTermsContent.verify(fixture('é'), utf8.encode('e\u0301')),
        throwsFormatException,
      );
    },
  );

  for (final bytes in <List<int>>[
    [],
    [255],
    [239, 187, 191, 65],
    [65, 13, 10],
    [65, 0],
  ]) {
    test('Strict UTF-8 profile rejects $bytes', () {
      expect(
        () => VerifiedTermsContent.verify(fixture('A'), bytes),
        throwsFormatException,
      );
    });
  }

  test('Legacy configuration metadata never implies legal approval', () {
    final terms = PurchaseTerms.fromJson({
      'terms_version': 'legacy',
      'document_url': 'https://terms.invalid/legacy',
      'document_sha256': fixtureTermsHash,
      'acceptance_required_for_purchase': false,
      'approved_document': null,
      'generation': 0,
    });
    expect(terms.isApproved, isFalse);
    expect(terms.documentUrl, isNull);
    expect(
      () => VerifiedTermsContent.verify(terms, utf8.encode(fixtureTermsText)),
      throwsFormatException,
    );
  });

  test(
    'Document download hashes actual bytes and forwards no API credentials',
    () async {
      final adapter = DocumentAdapter(utf8.encode(fixtureTermsText));
      final dio = Dio()..httpClientAdapter = adapter;
      final repo = DebtRepository(api: testApi(), documents: dio);
      final content = await repo.termsContent(fixture(fixtureTermsText));
      expect(content.calculatedHash, fixtureTermsHash);
      expect(adapter.request!.headers.containsKey('Authorization'), isFalse);
      expect(adapter.request!.followRedirects, isFalse);
      final altered = DebtRepository(
        api: testApi(),
        documents: Dio()
          ..httpClientAdapter = DocumentAdapter(
            utf8.encode('$fixtureTermsText altered'),
          ),
      );
      await expectLater(
        altered.termsContent(fixture(fixtureTermsText)),
        throwsException,
      );
      final html = DebtRepository(
        api: testApi(),
        documents: Dio()
          ..httpClientAdapter = DocumentAdapter(
            utf8.encode(fixtureTermsText),
            media: 'text/html',
          ),
      );
      await expectLater(
        html.termsContent(fixture(fixtureTermsText)),
        throwsException,
      );
    },
  );

  test(
    'Outage preserves server-confirmed consent and wallet/debt recovery',
    () async {
      final repo = IntegrityRepository()..accepted = true;
      repo.response = debtSummaryJson(debt: 0, wallet: 20000, accepted: true);
      final state = DebtProvider(repository: repo);
      await state.refresh();
      expect(state.contentVerified, isTrue);
      repo.failContent = true;
      await state.refresh();
      expect(state.accepted, isTrue);
      expect(state.summary!.walletBalance, 20000);
      expect(state.purchaseBlocked, isFalse);
      expect(state.error, isNull);
      expect(state.contentError, isNotNull);
      expect(state.contentVerified, isFalse);
      expect(
        await state.acceptCurrentTerms(expectedIdentity: state.terms!.identity),
        isFalse,
      );
      expect(repo.submittedHash, isNull);
      state.dispose();
    },
  );

  test(
    'Stale async document cannot restore consent after metadata changes or logout',
    () async {
      final repo = IntegrityRepository();
      final state = DebtProvider(repository: repo);
      repo.pending = Completer<VerifiedTermsContent>();
      final oldTerms = await repo.currentTerms();
      final first = state.loadTerms();
      await Future<void>.delayed(Duration.zero);
      final pending = repo.pending!;
      repo.pending = null;
      repo.version = 'terms-v2';
      await state.loadTerms();
      pending.complete(
        VerifiedTermsContent.verify(oldTerms, utf8.encode(fixtureTermsText)),
      );
      await first;
      expect(state.terms!.version, 'terms-v2');
      expect(state.content!.identity, state.terms!.identity);
      repo.pending = Completer<VerifiedTermsContent>();
      final logout = state.loadContent();
      state.reset();
      repo.pending!.complete(
        VerifiedTermsContent.verify(
          await repo.currentTerms(),
          utf8.encode(fixtureTermsText),
        ),
      );
      await logout;
      expect(state.content, isNull);
      state.dispose();
    },
  );

  test(
    'Verified consent submits calculated digest and recovers after restart',
    () async {
      final repo = IntegrityRepository();
      final state = DebtProvider(repository: repo);
      await state.refresh();
      expect(
        await state.acceptCurrentTerms(expectedIdentity: state.terms!.identity),
        isTrue,
      );
      expect(repo.submittedHash, state.content!.calculatedHash);
      final restarted = DebtProvider(repository: repo);
      await restarted.refresh();
      expect(restarted.accepted, isTrue);
      state.dispose();
      restarted.dispose();
    },
  );

  for (final approved in [false, true]) {
    testWidgets(
      'Accept and checkbox disabled for ${approved ? 'altered' : 'unapproved'} document',
      (tester) async {
        final repo = IntegrityRepository()
          ..approved = approved
          ..failContent = true;
        if (!approved) {
          repo.response = debtSummaryJson(
            version: 'legacy-config-only',
            enabled: false,
          );
        }
        final state = DebtProvider(repository: repo);
        await tester.pumpWidget(
          ProviderScope(
            overrides: [debtProvider.overrideWith((ref) => state)],
            child: const MaterialApp(home: TermsScreen()),
          ),
        );
        await tester.pumpAndSettle();
        expect(
          tester
              .widget<CheckboxListTile>(find.byType(CheckboxListTile))
              .onChanged,
          isNull,
        );
        expect(
          tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
          isNull,
        );
        expect(repo.acceptedVersions, isEmpty);
      },
    );
  }

  testWidgets(
    'Displayed content is the exact verified text at a narrow layout',
    (tester) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      const text = 'TEST FIXTURE ONLY\nĐiều khoản ví điện tử.\n';
      final terms = fixture(text);
      final content = VerifiedTermsContent.verify(terms, utf8.encode(text));
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: TermsConsent(
                terms: terms,
                checked: false,
                verified: true,
                contentText: content.text,
                onChanged: (_) {},
              ),
            ),
          ),
        ),
      );
      expect(
        find.byWidgetPredicate(
          (widget) => widget is SelectableText && widget.data == text,
        ),
        findsOneWidget,
      );
      expect(
        tester
            .widget<CheckboxListTile>(find.byType(CheckboxListTile))
            .onChanged,
        isNotNull,
      );
      expect(tester.takeException(), isNull);
    },
  );

  test(
    'REST consent version race is rejected instead of marking the old document accepted',
    () async {
      final api = RecordingApi();
      api.respond = (path, data, query) async => {
        'accepted': true,
        'terms_version': 'new-version',
      };
      await expectLater(
        DebtRepository(
          api: api,
        ).hasAcceptedCurrentTerms(expectedVersion: 'old-version'),
        throwsException,
      );
    },
  );

  testWidgets(
    'Metadata generation change clears the checkbox even for the same version',
    (tester) async {
      final repo = IntegrityRepository();
      final state = DebtProvider(repository: repo);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [debtProvider.overrideWith((ref) => state)],
          child: const MaterialApp(home: TermsScreen()),
        ),
      );
      await tester.pumpAndSettle();
      final checkbox = find.byType(CheckboxListTile);
      await tester.ensureVisible(checkbox);
      await tester.tap(checkbox);
      await tester.pump();
      expect(tester.widget<CheckboxListTile>(checkbox).value, isTrue);
      repo.generation++;
      await state.loadTerms();
      await tester.pump();
      expect(tester.widget<CheckboxListTile>(checkbox).value, isFalse);
      expect(
        tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNull,
      );
    },
  );

  testWidgets(
    'No approval with feature OFF allows account registration without fabricated consent',
    (tester) async {
      final repo = IntegrityRepository()..approved = false;
      final state = DebtProvider(repository: repo);
      final auth = ConsentAuth();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            debtProvider.overrideWith((ref) => state),
            authProvider.overrideWith((ref) => auth),
            registrationTermsProvider.overrideWith(
              (ref) => registrationController(),
            ),
          ],
          child: const MaterialApp(
            home: LoginScreen(initialRegisterMode: true),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'TEST FIXTURE');
      await tester.enterText(fields.at(1), 'fixture@example.com');
      await tester.enterText(fields.at(3), 'test-password');
      FocusManager.instance.primaryFocus?.unfocus();
      tester.testTextInput.hide();
      await tester.pumpAndSettle();
      final create = find.widgetWithText(ElevatedButton, 'Tạo tài khoản');
      await tester.ensureVisible(create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(auth.registerCalls, 1);
      expect(auth.registeredVersion, isNull);
      expect(auth.registeredHash, isNull);
      expect(repo.acceptedVersions, isEmpty);
    },
  );

  testWidgets(
    'A previous button callback cannot accept a newly loaded purchase agreement',
    (tester) async {
      final repo = IntegrityRepository();
      final state = DebtProvider(repository: repo);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [debtProvider.overrideWith((ref) => state)],
          child: const MaterialApp(home: TermsScreen()),
        ),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byType(CheckboxListTile));
      await tester.tap(find.byType(CheckboxListTile));
      await tester.pump();
      final previousTap = tester
          .widget<FilledButton>(find.byType(FilledButton))
          .onPressed!;
      // Complete a new metadata/content load before rebuilding the old button.
      repo.generation++;
      await state.loadTerms();
      previousTap();
      await tester.pumpAndSettle();
      expect(repo.acceptedVersions, isEmpty);
      expect(repo.submittedHash, isNull);
      expect(state.error, contains('Vui lòng đọc và chọn lại'));
      expect(
        tester.widget<CheckboxListTile>(find.byType(CheckboxListTile)).value,
        isFalse,
      );
    },
  );

  for (final brightness in Brightness.values) {
    testWidgets(
      'Purchase agreement is explicit at 320px and 1.5x text in $brightness',
      (tester) async {
        tester.view.physicalSize = const Size(320, 640);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final repo = IntegrityRepository();
        final state = DebtProvider(repository: repo);
        await tester.pumpWidget(
          ProviderScope(
            overrides: [debtProvider.overrideWith((ref) => state)],
            child: MaterialApp(
              theme: ThemeData(brightness: brightness),
              builder: (context, child) => MediaQuery(
                data: MediaQuery.of(
                  context,
                ).copyWith(textScaler: const TextScaler.linear(1.5)),
                child: child!,
              ),
              home: const TermsScreen(),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(
          find.textContaining('Thỏa thuận mua hàng & công nợ —'),
          findsOneWidget,
        );
        expect(
          find.textContaining('riêng với Điều khoản tài khoản'),
          findsOneWidget,
        );
        final checkbox = find.byType(CheckboxListTile);
        await tester.ensureVisible(checkbox);
        await tester.pumpAndSettle();
        expect(tester.widget<CheckboxListTile>(checkbox).value, isFalse);
        expect(
          find.textContaining('tự động trả nợ khi nạp ví.'),
          findsOneWidget,
        );
        await tester.tap(checkbox);
        await tester.pump();
        final submit = find.byType(FilledButton);
        await tester.scrollUntilVisible(
          submit,
          200,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.pumpAndSettle();
        await tester.tap(submit);
        await tester.pumpAndSettle();
        expect(repo.acceptedVersions, ['terms-v1']);
        expect(repo.submittedHash, fixtureTermsHash);
        expect(tester.takeException(), isNull);
      },
    );
  }
}
