import '../../data/models/verified_terms_content.dart';
import 'package:flutter/foundation.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import '../../data/models/debt_models.dart';
import '../../data/repositories/debt_repository.dart';

class DebtProvider extends ChangeNotifier {
  final DebtRepository _repo;
  DebtProvider({required DebtRepository repository}) : _repo = repository;

  DebtSummary? _summary;
  PurchaseTerms? _terms;
  bool? _accepted;
  VerifiedTermsContent? _content;
  String? _contentError;
  int _contentRequest = 0;
  VerifiedTermsContent? get content =>
      _content?.identity == _terms?.identity ? _content : null;
  String? get contentError => _contentError;
  bool get contentVerified => content != null;

  Future<void> loadContent() async {
    final request = ++_contentRequest;
    final terms = _terms;
    _content = null;
    _contentError = null;
    notifyListeners();
    if (terms == null || !terms.isApproved) return;
    try {
      final result = await _repo.termsContent(terms);
      if (request != _contentRequest ||
          _disposed ||
          terms.identity != _terms?.identity) {
        return;
      }
      _content = result;
    } catch (_) {
      if (request != _contentRequest || _disposed) return;
      _contentError =
          'Không thể xác minh nội dung điều khoản. Vui lòng tải lại.';
    }
    notifyListeners();
  }

  void _setTerms(PurchaseTerms terms) {
    if (_terms?.identity != terms.identity) {
      _accepted = null;
      _contentRequest++;
      _content = null;
      _contentError = null;
    }
    _terms = terms;
  }

  List<DebtRecord> _debts = [];
  List<DebtRepayment> _repayments = [];
  String? _error;
  bool _loading = false;
  int _requestVersion = 0;
  bool _disposed = false;

  DebtSummary? get summary => _summary;
  PurchaseTerms? get terms => _terms;
  bool? get accepted => _accepted;
  List<DebtRecord> get debts => List.unmodifiable(_debts);
  List<DebtRepayment> get repayments => List.unmodifiable(_repayments);
  String? get error => _error;
  bool get loading => _loading;
  bool get purchaseBlocked =>
      (_summary?.debtSettlementEnabled == true ||
          (_summary?.outstandingDebtTotal ?? 0) > 0) &&
      _summary?.purchaseEligible == false;

  DebtRecord? debtForOrder(String orderId) {
    for (final debt in _debts) {
      if (debt.orderId == orderId) return debt;
    }
    return null;
  }

  int repaidForTopup(String topupId) => _repayments
      .where((item) => item.topupId == topupId)
      .fold<int>(0, (sum, item) => sum + item.amount);

  Future<void> loadTerms() async {
    _contentRequest++;
    _content = null;
    notifyListeners();
    final request = ++_requestVersion;
    try {
      final terms = await _repo.currentTerms();
      if (request != _requestVersion || _disposed) return;
      _setTerms(terms);
      _error = null;
      await loadContent();
    } on AppException catch (error) {
      if (request == _requestVersion) _error = error.message;
    } catch (_) {
      if (request == _requestVersion) {
        _error = 'Chưa thể xác minh điều khoản từ máy chủ.';
      }
    } finally {
      if (request == _requestVersion) notifyListeners();
    }
  }

  Future<void> refresh() async {
    final request = ++_requestVersion;
    _contentRequest++;
    _content = null;
    _loading = true;
    notifyListeners();
    try {
      final terms = await _repo.currentTerms();
      final summary = await _repo.summary();
      if (summary.termsVersion != terms.version) {
        throw const AppException(
          message: 'Điều khoản vừa thay đổi. Vui lòng tải lại.',
        );
      }
      final accepted = await _repo.hasAcceptedCurrentTerms(
        expectedVersion: terms.version,
      );
      final debts = await _repo.debts();
      final repayments = await _repo.repayments();
      if (request != _requestVersion) return;
      _setTerms(terms);
      _summary = summary;
      _accepted = accepted;
      _debts = debts;
      _repayments = repayments;
      _error = null;
      // Document outages must not revoke server-confirmed existing consent.
      await loadContent();
    } on AppException catch (error) {
      if (request == _requestVersion) _error = error.message;
    } catch (_) {
      if (request == _requestVersion) {
        _error = 'Chưa thể xác minh thông tin công nợ từ máy chủ.';
      }
    } finally {
      if (request == _requestVersion) {
        _loading = false;
        notifyListeners();
      }
    }
  }

  Future<bool> acceptCurrentTerms({required String expectedIdentity}) async {
    final request = _requestVersion;
    final terms = _terms;
    // The tap belongs to the document the user selected, even if a metadata
    // refresh completes before Flutter rebuilds that button's callback.
    if (terms != null && terms.identity != expectedIdentity) {
      _error = 'Thỏa thuận vừa thay đổi. Vui lòng đọc và chọn lại.';
      notifyListeners();
      return false;
    }
    if (terms == null || !contentVerified) {
      await loadTerms();
      return false;
    }
    try {
      await _repo.acceptTerms(
        terms.version,
        displayedContentHash: content!.calculatedHash,
      );
      if (request != _requestVersion) return false;
      await refresh();
      return _accepted == true;
    } on AppException catch (error) {
      if (request != _requestVersion) return false;
      _error = error.message;
      _contentRequest++;
      _content = null;
      notifyListeners();
      return false;
    }
  }

  Future<bool> acknowledgeDemo(Map<String, dynamic> decisions) async {
    if (_terms?.mode != 'demo') return false;
    try {
      await _repo.acknowledgeDemo(decisions);
      await refresh();
      return _terms?.mode == 'demo' && _accepted == true;
    } on AppException catch (error) {
      _error = error.message;
      notifyListeners();
      return false;
    }
  }

  Future<DebtRecord?> loadDebt(String id) async {
    final request = _requestVersion;
    try {
      final debt = await _repo.debt(id);
      if (request != _requestVersion) return null;
      final index = _debts.indexWhere((item) => item.id == id);
      if (index >= 0) _debts[index] = debt;
      notifyListeners();
      return debt;
    } on AppException catch (error) {
      if (request != _requestVersion) return null;
      _error = error.message;
      notifyListeners();
      return null;
    }
  }

  @override
  void notifyListeners() {
    if (!_disposed) super.notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _requestVersion++;
    super.dispose();
  }

  void reset() {
    _requestVersion++;
    _summary = null;
    _terms = null;
    _contentRequest++;
    _content = null;
    _contentError = null;
    _accepted = null;
    _debts = [];
    _repayments = [];
    _error = null;
    _loading = false;
    notifyListeners();
  }
}
