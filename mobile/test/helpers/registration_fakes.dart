import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/registration_terms_controller.dart';
import 'debt_fakes.dart';

Map<String, dynamic> registrationFixture({
  String mode = 'active',
  int generation = 1,
  bool? includePrivacy,
  String? privacyStatus,
  bool includeResearch = true,
}) {
  Map<String, dynamic> doc(String purpose) {
    final text =
        '${mode == 'draft' ? 'DRAFT' : 'TEST FIXTURE ONLY'} — $purpose\n';
    return {
      if (purpose == 'privacy' && privacyStatus != null)
        'status': privacyStatus,
      'version': 'TEST-v$generation',
      'content': text,
      'document_sha256': sha256.convert(utf8.encode(text)).toString(),
    };
  }

  return {
    'mode': mode,
    'generation': mode == 'active' ? generation : 0,
    'documents': mode == 'off'
        ? <String, dynamic>{}
        : {
            'terms': doc('terms'),
            'summary': doc('summary'),
            if (includePrivacy ?? mode == 'active') 'privacy': doc('privacy'),
            if (mode == 'active' && includeResearch)
              'research': doc('research'),
          },
  };
}

RegistrationTermsController registrationController({String mode = 'off'}) {
  final api = RecordingApi()
    ..respond = (_, _, _) async => registrationFixture(mode: mode);
  return RegistrationTermsController(api);
}
