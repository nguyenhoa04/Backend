import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/debt/data/models/debt_models.dart';
import 'package:smart_vending_app/features/debt/data/repositories/debt_repository.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'debt_management_test.dart' show ConsentAuth;
import 'helpers/debt_fakes.dart';
import 'auth_validation_errors_test.dart' show authResponse;
import 'registration_consent_restoration_test.dart'
    show
        accountFixture,
        registration,
        reveal,
        tick,
        choice,
        create,
        RequiredPurchaseRepository;

Map<String, dynamic> academicDocuments() {
  const root = '../docs/legal/review-2026-10-21/academic-demo-2026-10-22';
  final manifest =
      jsonDecode(File('$root/review-manifest.json').readAsStringSync())
          as Map<String, dynamic>;
  return {
    'mode': 'demo',
    'generation': 0,
    'legal_consent': false,
    'instance_id': '12345678-1234-4234-8234-123456789abc',
    'documents': {
      for (final entry
          in (manifest['documents'] as Map<String, dynamic>).entries)
        entry.key: {
          'version': entry.value['version'],
          'document_sha256': entry.value['sha256'],
          'content': File('$root/${entry.value['file']}').readAsStringSync(),
          'status': 'DRAFT',
        },
    },
  };
}

Future<void> read(WidgetTester tester, String purpose) async {
  final button = find.byKey(ValueKey('open-registration-$purpose'));
  await reveal(tester, button);
  await tester.tap(button);
  await tester.pumpAndSettle();
  expect(
    find.text('THỬ NGHIỆM HỌC THUẬT · DỰ THẢO — CHƯA CÓ HIỆU LỰC'),
    findsOneWidget,
  );
  if (purpose == 'purchase') {
    expect(
      find.byKey(const ValueKey('verified-purchase-text')),
      findsOneWidget,
    );
  } else {
    expect(find.byType(Markdown), findsOneWidget);
  }
  await tester.tap(find.byKey(const ValueKey('close-registration-document')));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'Demo inline document link reads without toggling; card then toggles manually',
    (tester) async {
      final accounts = accountFixture(academicDocuments());
      await registration(
        tester,
        accounts,
        DebtProvider(
          repository: RequiredPurchaseRepository()..approved = false,
        ),
        ConsentAuth(),
      );
      final row = find.byKey(const ValueKey('registration-consent-terms'));
      await reveal(tester, row);
      final text = find.descendant(
        of: row,
        matching: find.byWidgetPredicate(
          (w) =>
              w is RichText &&
              w.text.toPlainText().contains('Điều khoản sử dụng'),
        ),
      );
      final paragraph = tester.renderObject<RenderParagraph>(text.first);
      final start = paragraph.text.toPlainText().indexOf('Điều khoản sử dụng');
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
      expect(find.byType(Markdown), findsOneWidget);
      await tester.tap(
        find.byKey(const ValueKey('close-registration-document')),
      );
      await tester.pumpAndSettle();
      expect(accounts.termsChecked, isFalse);
      expect(accounts.canChoose('terms'), isTrue);
      await reveal(tester, row);
      final rect = tester.getRect(row);
      await tester.tapAt(Offset(rect.right - 6, rect.center.dy));
      await tester.pumpAndSettle();
      expect(accounts.termsChecked, isTrue);
      expect(accounts.privacyChecked, isFalse);
      expect(accounts.purchaseChecked, isFalse);
    },
  );
  for (final brightness in [Brightness.light, Brightness.dark]) {
    testWidgets(
      'Demo at 320px/1.5x $brightness requires read/manual choices and sends no official proof',
      (tester) async {
        final accounts = accountFixture(academicDocuments());
        final auth = ConsentAuth();
        final debt = DebtProvider(
          repository: RequiredPurchaseRepository()..approved = false,
        );
        await registration(
          tester,
          accounts,
          debt,
          auth,
          width: 320,
          scale: 1.5,
          brightness: brightness,
        );
        expect(find.byType(Checkbox), findsNWidgets(4));
        for (final purpose in ['terms', 'privacy', 'research', 'purchase']) {
          expect(tester.widget<Checkbox>(choice(purpose)).value, isFalse);
        }
        for (final purpose in ['terms', 'privacy', 'purchase']) {
          expect(tester.widget<Checkbox>(choice(purpose)).onChanged, isNull);
          await read(tester, purpose);
          expect(tester.widget<Checkbox>(choice(purpose)).value, isFalse);
          expect(tester.widget<Checkbox>(choice(purpose)).onChanged, isNotNull);
          expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
          await tick(tester, purpose);
        }
        expect(accounts.evidence, isNull);
        expect(accounts.isDocumentApproved('terms'), isFalse);
        expect(tester.widget<ElevatedButton>(create).onPressed, isNotNull);
        // Optional choice is independent and cannot gate the CTA.
        await tick(tester, 'research');
        expect(accounts.researchChecked, isTrue);
        expect(tester.widget<ElevatedButton>(create).onPressed, isNotNull);
        await tick(tester, 'research');
        await tick(tester, 'privacy');
        expect(accounts.purchaseChecked, isTrue);
        expect(accounts.termsChecked, isTrue);
        expect(tester.widget<ElevatedButton>(create).onPressed, isNull);
        await tick(tester, 'privacy');
        final fields = find.byType(TextFormField);
        await tester.enterText(fields.at(0), 'Academic Demo');
        await tester.enterText(fields.at(1), 'academic@example.com');
        await tester.enterText(fields.at(3), 'StrongPass123');
        await reveal(tester, create);
        await tester.tap(create);
        await tester.pumpAndSettle();
        expect(auth.registerCalls, 1);
        expect(auth.registeredAccountConsents, isNull);
        expect(auth.registeredVersion, isNull);
        expect(auth.registeredHash, isNull);
        expect(
          auth.registeredDemoAcknowledgements!['research_optional'],
          isFalse,
        );
        for (final purpose in ['terms', 'privacy', 'purchase']) {
          expect(
            auth.registeredDemoAcknowledgements![purpose]['confirmed'],
            isTrue,
          );
        }
        expect(tester.takeException(), isNull);
      },
    );
  }

  for (final failure in ['loading', 'missing', 'hash', 'status', 'mode']) {
    test(
      'Demo $failure cannot produce a ready registration or official consent',
      () async {
        final data = academicDocuments();
        if (failure == 'missing') (data['documents'] as Map).remove('purchase');
        if (failure == 'hash') {
          data['documents']['privacy']['document_sha256'] = '0' * 64;
        }
        if (failure == 'status') {
          data['documents']['terms']['status'] = 'APPROVED';
        }
        if (failure == 'mode') data['legal_consent'] = true;
        final controller = accountFixture(data);
        if (failure != 'loading') await controller.load();
        for (final purpose in ['terms', 'privacy', 'purchase']) {
          controller.choose(purpose, true);
        }
        expect(controller.ready, isFalse);
        expect(controller.evidence, isNull);
        expect(controller.demoAcknowledgements, isNull);
        controller.dispose();
      },
    );
  }

  test(
    'Reload/version change resets independent demo choices and read state',
    () async {
      final data = academicDocuments();
      final controller = accountFixture(data);
      await controller.load();
      for (final purpose in ['terms', 'privacy', 'purchase']) {
        controller.markRead(purpose, controller.documents[purpose]!.hash);
        controller.choose(purpose, true);
      }
      controller.choose('research', true);
      expect(controller.ready, isTrue);
      expect(controller.demoAcknowledgements!['research_optional'], isTrue);
      data['documents']['purchase']['version'] += '-v2';
      await controller.load();
      expect(controller.ready, isFalse);
      expect(controller.purchaseChecked, isFalse);
      expect(controller.termsChecked, isFalse);
      expect(controller.privacyChecked, isFalse);
      expect(controller.researchChecked, isFalse);
      expect(controller.canChoose('purchase'), isFalse);
      controller.dispose();
    },
  );

  test(
    'Demo wire payload and status remain separate from official consent',
    () async {
      final accounts = accountFixture(academicDocuments());
      await accounts.load();
      for (final purpose in ['terms', 'privacy', 'purchase']) {
        accounts.markRead(purpose, accounts.documents[purpose]!.hash);
        accounts.choose(purpose, true);
      }
      final api = RecordingApi()..respond = (_, _, _) async => authResponse();
      await AuthRepository(api: api).register(
        email: 'demo@example.com',
        fullName: 'Demo User',
        password: 'StrongPass123',
        demoAcknowledgements: accounts.demoAcknowledgements,
      );
      final payload = api.calls.last.data as Map;
      expect(payload['demo_acknowledgements'], accounts.demoAcknowledgements);
      expect(payload.containsKey('account_consents'), isFalse);
      expect(payload.containsKey('terms_version'), isFalse);
      expect(payload.containsKey('displayed_content_hash'), isFalse);
      api.respond = (_, _, _) async => {
        'mode': 'demo',
        'terms_version': 'demo-v1',
        'accepted': false,
        'demo_acknowledged': true,
      };
      expect(
        await DebtRepository(
          api: api,
        ).hasAcceptedCurrentTerms(expectedVersion: 'demo-v1'),
        isTrue,
      );
      api.respond = (_, _, _) async => {
        'mode': 'official',
        'terms_version': 'v1',
        'accepted': false,
        'demo_acknowledged': true,
      };
      expect(
        await DebtRepository(
          api: api,
        ).hasAcceptedCurrentTerms(expectedVersion: 'v1'),
        isFalse,
      );
      final official = PurchaseTerms.fromJson({
        'terms_version': 'v1',
        'mode': 'demo',
        'acceptance_required_for_purchase': true,
        'approved_document': null,
      });
      expect(official.isApproved, isFalse);
      accounts.dispose();
    },
  );
}
