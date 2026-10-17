import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:smart_vending_app/features/debt/data/models/verified_terms_content.dart';
import 'package:dio/dio.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/debt/data/models/debt_models.dart';
import 'package:smart_vending_app/features/debt/data/repositories/debt_repository.dart';

ApiClient testApi() => ApiClient(
  tokenStorage: TokenStorage(),
  backendConfigStorage: BackendConfigStorage(),
);

Map<String, dynamic> debtSummaryJson({
  int debt = 10000,
  int wallet = 0,
  int minimum = 20000,
  bool enabled = true,
  bool accepted = false,
  String version = 'terms-v1',
}) => {
  'outstanding_debt_total': debt,
  'wallet_balance': wallet,
  'minimum_balance': minimum,
  'required_topup': debt + (wallet < minimum ? minimum - wallet : 0),
  'purchase_eligible': debt == 0 && wallet >= minimum && (!enabled || accepted),
  'eligibility_reasons': [
    if (debt > 0) 'outstanding_debt',
    if (wallet < minimum) 'insufficient_balance',
    if (enabled && !accepted) 'terms_acceptance_required',
  ],
  'debt_settlement_enabled': enabled,
  'terms_version': version,
  'terms_acceptance_required': enabled,
  'terms_accepted': accepted,
};

Map<String, dynamic> debtJson({
  String id = 'debt-1',
  String orderId = 'order-live',
  int remaining = 10000,
  List<Map<String, dynamic>> repayments = const [],
}) => {
  'id': id,
  'order_id': orderId,
  'session_id': 'session-live',
  'original_amount': 10000,
  'remaining_amount': remaining,
  'status': remaining == 0 ? 'PAID' : 'OPEN',
  'due_at': null,
  'written_off_at': null,
  'created_at': '2026-10-16T10:00:00Z',
  'repayments': repayments,
};

// TEST FIXTURE ONLY. This body and approval metadata are not runtime legal terms.
const fixtureTermsText = 'TEST FIXTURE ONLY — not legal terms.\n';
final fixtureTermsHash = sha256
    .convert(utf8.encode(fixtureTermsText))
    .toString();

class FakeDebtRepository extends DebtRepository {
  FakeDebtRepository() : super(api: testApi());
  int refreshes = 0;
  String version = 'terms-v1';
  int generation = 1;
  bool accepted = false;
  Map<String, dynamic> response = debtSummaryJson();
  List<DebtRecord> records = [];
  List<DebtRepayment> allocations = [];
  Future<DebtSummary> Function()? getSummary;
  Object? failure;
  final acceptedVersions = <String>[];

  @override
  Future<PurchaseTerms> currentTerms() async => PurchaseTerms(
    version: version,
    documentUrl: 'https://example.invalid/terms',
    documentId: 'TEST-FIXTURE-$version',
    generation: generation,
    contentEncoding: 'utf8-plain-text-v1',
    documentSha256: fixtureTermsHash,
    requiredForPurchase: response['debt_settlement_enabled'] as bool,
  );
  @override
  Future<DebtSummary> summary() async {
    refreshes++;
    if (failure != null) throw failure!;
    return getSummary != null ? getSummary!() : DebtSummary.fromJson(response);
  }

  @override
  Future<bool> hasAcceptedCurrentTerms({String? expectedVersion}) async =>
      accepted;
  @override
  Future<VerifiedTermsContent> termsContent(PurchaseTerms terms) async =>
      VerifiedTermsContent.verify(terms, utf8.encode(fixtureTermsText));

  @override
  Future<void> acceptTerms(
    String value, {
    required String displayedContentHash,
  }) async {
    if (displayedContentHash != fixtureTermsHash) {
      throw const FormatException("Invalid test consent hash");
    }
    acceptedVersions.add(value);
    accepted = true;
    response = {...response, 'terms_accepted': true};
  }

  @override
  Future<List<DebtRecord>> debts() async {
    if (failure != null) throw failure!;
    return records;
  }

  @override
  Future<DebtRecord> debt(String id) async =>
      records.firstWhere((item) => item.id == id);
  @override
  Future<List<DebtRepayment>> repayments() async => allocations;
}

class RecordingApi extends ApiClient {
  RecordingApi()
    : super(
        tokenStorage: TokenStorage(),
        backendConfigStorage: BackendConfigStorage(),
      );
  final calls =
      <
        ({
          String path,
          Object? data,
          Map<String, dynamic>? query,
          Map<String, dynamic>? headers,
        })
      >[];
  Future<Object?> Function(
    String path,
    Object? data,
    Map<String, dynamic>? query,
  )?
  respond;
  @override
  Future<Response<dynamic>> get(
    String path, {
    Map<String, dynamic>? queryParameters,
    Map<String, dynamic>? headers,
  }) async {
    calls.add((
      path: path,
      data: null,
      query: queryParameters,
      headers: headers,
    ));
    return Response(
      requestOptions: RequestOptions(path: path),
      data: await respond?.call(path, null, queryParameters),
    );
  }

  @override
  Future<Response<dynamic>> post(
    String path, {
    dynamic data,
    Map<String, dynamic>? queryParameters,
    Map<String, dynamic>? headers,
  }) async {
    calls.add((
      path: path,
      data: data,
      query: queryParameters,
      headers: headers,
    ));
    return Response(
      requestOptions: RequestOptions(path: path),
      data: await respond?.call(path, data, queryParameters),
    );
  }
}
