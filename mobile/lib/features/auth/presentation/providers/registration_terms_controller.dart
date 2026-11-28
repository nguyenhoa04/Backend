import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';

enum TermsPublicationState { draft, approved, awaitingApproval, superseded }

enum RegistrationBlockReason {
  loadingDocuments,
  verificationFailed,
  privacyUnavailable,
  termsUnavailable,
  requiredChoices,
  serverUnavailable,
}

class AccountLegalDocument {
  final String version;
  final String hash;
  final String text;
  final String? approvalStatus;
  AccountLegalDocument(Map<String, dynamic> json)
    : version = json['version'] as String,
      hash = json['document_sha256'] as String,
      text = json['content'] as String,
      approvalStatus = json['status'] as String? {
    final bytes = utf8.encode(text);
    if (version.trim().isEmpty ||
        !RegExp(r'^[0-9a-f]{64}$').hasMatch(hash) ||
        bytes.isEmpty ||
        bytes.length > 1048576 ||
        bytes.contains(0) ||
        bytes.contains(13) ||
        text.startsWith('\uFEFF') ||
        sha256.convert(bytes).toString() != hash) {
      throw const FormatException('Nội dung không khớp mã SHA-256.');
    }
  }
  Map<String, dynamic> decision() => {
    'version': version,
    'document_sha256': hash,
    'confirmed': true,
  };
}

class RegistrationTermsController extends ChangeNotifier {
  final ApiClient api;
  RegistrationTermsController(this.api);
  String mode = 'loading';
  int generation = 0;
  String? instanceId;
  bool purchaseChecked = false;
  final Set<String> _read = {};
  Map<String, AccountLegalDocument> documents = {};
  bool termsChecked = false;
  bool privacyChecked = false;
  bool researchChecked = false;
  String? error;
  String? availabilityMessage;
  int _request = 0;
  bool _disposed = false;

  bool get isDemo => mode == 'demo' && generation == 0 && instanceId != null;

  bool canRead(String purpose) => isDemo
      ? documents[purpose]?.approvalStatus == 'DRAFT'
      : canChoose(purpose);

  void markRead(String purpose, String hash) {
    if (!_disposed && isDemo && documents[purpose]?.hash == hash) {
      _read.add(purpose);
      notifyListeners();
    }
  }

  bool get isDraft => mode == 'draft' && generation == 0;
  // Only effective server publications can produce legal evidence. A verified
  // draft is readable/interactive for preview, but is never an approved document.
  bool isDocumentApproved(String purpose) {
    final document = documents[purpose];
    return mode == 'active' &&
        generation > 0 &&
        document != null &&
        (document.approvalStatus == 'APPROVED' ||
            document.approvalStatus == null);
  }

  bool canChoose(String purpose) {
    if (isDemo) {
      if (purpose == 'research') return true;
      return canRead(purpose) && _read.contains(purpose);
    }
    if (purpose == 'research' && isDraft) return true;
    final document = documents[purpose];
    if (document == null) return false;
    if (isDraft) {
      return document.approvalStatus == null ||
          document.approvalStatus == 'DRAFT' ||
          document.approvalStatus == 'APPROVED';
    }
    return isDocumentApproved(purpose);
  }

  bool get ready =>
      mode == 'off' ||
      ((isDraft || isDemo || (mode == 'active' && generation > 0)) &&
          canChoose('terms') &&
          canChoose('privacy') &&
          termsChecked &&
          privacyChecked &&
          (!isDemo || (canChoose('purchase') && purchaseChecked)));

  /// Read-only presentation state. This does not alter consent eligibility.
  TermsPublicationState? get termsPublicationState {
    final terms = documents['terms'];
    if (terms == null) return null;
    if (isDraft) return TermsPublicationState.draft;
    if (mode != 'active' || generation <= 0) return null;
    return switch (terms.approvalStatus) {
      'SUPERSEDED' => TermsPublicationState.superseded,
      'APPROVED' || null => TermsPublicationState.approved,
      _ => TermsPublicationState.awaitingApproval,
    };
  }

  RegistrationBlockReason? get registrationBlockReason {
    if (ready) return null;
    if (mode == 'loading') return RegistrationBlockReason.loadingDocuments;
    if (mode == 'unavailable') return RegistrationBlockReason.serverUnavailable;
    if (error != null || mode == 'error') {
      return RegistrationBlockReason.verificationFailed;
    }
    if (isDemo) return RegistrationBlockReason.requiredChoices;
    if (!canChoose('privacy')) {
      return RegistrationBlockReason.privacyUnavailable;
    }
    if (!canChoose('terms')) return RegistrationBlockReason.termsUnavailable;
    return RegistrationBlockReason.requiredChoices;
  }

  Map<String, dynamic>? get evidence => mode != 'active' || !ready
      ? null
      : {
          'generation': generation,
          'terms': documents['terms']!.decision(),
          'privacy': documents['privacy']!.decision(),
          if (researchChecked && canChoose('research'))
            'research': documents['research']!.decision(),
        };

  Map<String, dynamic>? get demoAcknowledgements => !isDemo || !ready
      ? null
      : {
          'instance_id': instanceId,
          for (final purpose in ['terms', 'privacy', 'purchase'])
            purpose: documents[purpose]!.decision(),
          'research_optional': researchChecked,
        };

  void choose(String purpose, bool value) {
    if (value && !canChoose(purpose)) return;
    if (purpose == 'terms') termsChecked = value;
    if (purpose == 'privacy') privacyChecked = value;
    if (purpose == 'research') researchChecked = value;
    if (purpose == 'purchase') purchaseChecked = value;
    notifyListeners();
  }

  Future<void> load() async {
    final request = ++_request;
    mode = 'loading';
    error = null;
    availabilityMessage = null;
    documents = {};
    instanceId = null;
    purchaseChecked = false;
    _read.clear();
    termsChecked = privacyChecked = researchChecked = false;
    notifyListeners();
    try {
      final response = await api.get('/account-terms/registration');
      final data = response.data as Map<String, dynamic>;
      final nextMode = data['mode'] as String;
      final nextGeneration = data['generation'] as int;
      final nextDocuments = <String, AccountLegalDocument>{};
      for (final entry in (data['documents'] as Map<String, dynamic>).entries) {
        try {
          nextDocuments[entry.key] = AccountLegalDocument(
            entry.value as Map<String, dynamic>,
          );
        } catch (_) {
          // Invalid optional research content is never displayed or submitted,
          // and cannot block otherwise valid mandatory account consent.
          if (entry.key != 'research') rethrow;
        }
      }
      if (!['active', 'draft', 'off', 'demo'].contains(nextMode) ||
          (nextMode == 'demo' &&
              (nextGeneration != 0 ||
                  data['legal_consent'] != false ||
                  data['instance_id'] is! String ||
                  !RegExp(
                    r'^[0-9a-f-]{36}$',
                  ).hasMatch(data['instance_id'] as String) ||
                  !['terms', 'summary', 'privacy', 'purchase'].every(
                    (p) => nextDocuments[p]?.approvalStatus == 'DRAFT',
                  ))) ||
          (nextMode == 'active' &&
              (nextGeneration <= 0 ||
                  !nextDocuments.keys.toSet().containsAll([
                    'terms',
                    'summary',
                  ]))) ||
          (nextMode == 'draft' &&
              (nextGeneration != 0 ||
                  !nextDocuments.keys.toSet().containsAll([
                    'terms',
                    'summary',
                  ])))) {
        throw const FormatException('Tài liệu đăng ký chưa sẵn sàng.');
      }
      if (_disposed || request != _request) return;
      mode = nextMode;
      instanceId = nextMode == 'demo' ? data['instance_id'] as String : null;
      generation = nextGeneration;
      documents = nextDocuments;
    } on ApiException catch (failure) {
      if (_disposed || request != _request) return;
      if (failure.errorCode == 'ACCOUNT_POLICY_UNAVAILABLE') {
        mode = 'unavailable';
        availabilityMessage =
            'Điều khoản sử dụng và chính sách dữ liệu đang chờ phê duyệt, xuất bản. Chưa thể xác nhận để đăng ký.';
      } else if (failure.statusCode == 404 || failure.statusCode == 501) {
        mode = 'unavailable';
        availabilityMessage =
            'Tài liệu điều khoản và chính sách dữ liệu chưa được máy chủ cung cấp. Chưa thể xác nhận để đăng ký.';
      } else {
        mode = 'error';
        error = 'Không thể tải tài liệu đăng ký. Vui lòng tải lại.';
      }
    } catch (_) {
      if (_disposed || request != _request) return;
      mode = 'error';
      error = 'Không thể xác minh tài liệu đăng ký. Vui lòng tải lại.';
    }
    notifyListeners();
  }

  Future<void> withdrawResearch() async {
    await api.post(
      isDemo
          ? '/academic-demo/research/withdraw'
          : '/account-terms/research/withdraw',
    );
    researchChecked = false;
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _request++;
    super.dispose();
  }
}
