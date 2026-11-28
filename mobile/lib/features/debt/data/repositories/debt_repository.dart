import 'package:dio/dio.dart';
import '../models/verified_terms_content.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/network/api_endpoints.dart';
import '../models/debt_models.dart';

class DebtRepository {
  final ApiClient _api;
  final Dio _documents;
  DebtRepository({required ApiClient api, Dio? documents})
    : _api = api,
      _documents =
          documents ??
          Dio(
            BaseOptions(
              connectTimeout: const Duration(seconds: 5),
              receiveTimeout: const Duration(seconds: 10),
              followRedirects: false,
            ),
          );

  Future<VerifiedTermsContent> termsContent(PurchaseTerms terms) async {
    final uri = Uri.tryParse(terms.documentUrl ?? '');
    if (!terms.isApproved ||
        uri == null ||
        uri.scheme != 'https' ||
        uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasFragment) {
      throw const AppException(
        message: 'Chưa có tài liệu điều khoản được phê duyệt.',
      );
    }
    try {
      // Separate client: never forward the customer's API bearer token to a document host.
      final response = await _documents.get<List<int>>(
        uri.toString(),
        options: Options(
          responseType: ResponseType.bytes,
          followRedirects: false,
          headers: {'Accept': 'text/plain', 'Accept-Encoding': 'identity'},
        ),
      );
      final media = (response.headers.value('content-type') ?? '')
          .toLowerCase()
          .replaceAll(' ', '');
      if (media.split(';').first != 'text/plain' ||
          media
              .split(';')
              .skip(1)
              .where((part) => part.startsWith('charset='))
              .any((part) => part != 'charset=utf-8')) {
        throw const FormatException('Expected UTF-8 plain text.');
      }
      return VerifiedTermsContent.verify(terms, response.data!);
    } catch (_) {
      throw const AppException(
        message: 'Không thể xác minh nội dung điều khoản. Vui lòng tải lại.',
      );
    }
  }

  Future<PurchaseTerms> currentTerms() async {
    final response = await _api.get(ApiEndpoints.currentTerms);
    return PurchaseTerms.fromJson(response.data as Map<String, dynamic>);
  }

  Future<bool> hasAcceptedCurrentTerms({String? expectedVersion}) async {
    final response = await _api.get(ApiEndpoints.termsAcceptance);
    final data = response.data as Map<String, dynamic>;
    if (expectedVersion != null && data['terms_version'] != expectedVersion) {
      throw const AppException(
        message: 'Điều khoản vừa thay đổi. Vui lòng tải lại.',
      );
    }
    // Explicitly separate simulated acknowledgement from official acceptance.
    return data['mode'] == 'demo'
        ? data['demo_acknowledged'] == true
        : data['accepted'] as bool;
  }

  Future<void> acceptTerms(
    String version, {
    required String displayedContentHash,
  }) async {
    await _api.post(
      ApiEndpoints.termsAcceptance,
      data: {
        'terms_version': version,
        'displayed_content_hash': displayedContentHash,
      },
    );
  }

  Future<void> acknowledgeDemo(Map<String, dynamic> decisions) async {
    await _api.post('/academic-demo/acknowledgements', data: decisions);
  }

  Future<DebtSummary> summary() async {
    final response = await _api.get(ApiEndpoints.debtSummary);
    return DebtSummary.fromJson(response.data as Map<String, dynamic>);
  }

  Future<List<DebtRecord>> debts() async {
    final rows = <DebtRecord>[];
    while (true) {
      final response = await _api.get(
        ApiEndpoints.debts,
        queryParameters: {'offset': rows.length, 'limit': 100},
      );
      final data = response.data as Map<String, dynamic>;
      if ((data['items'] as List<dynamic>).isEmpty &&
          rows.length < (data['total'] as int)) {
        throw const AppException(
          message: 'Danh sách đã thay đổi. Vui lòng tải lại.',
        );
      }
      rows.addAll(
        (data['items'] as List<dynamic>).map(
          (item) => DebtRecord.fromJson(item as Map<String, dynamic>),
        ),
      );
      if (rows.length >= (data['total'] as int)) return rows;
    }
  }

  Future<DebtRecord> debt(String id) async {
    final response = await _api.get(ApiEndpoints.debt(id));
    return DebtRecord.fromJson(response.data as Map<String, dynamic>);
  }

  Future<List<DebtRepayment>> repayments() async {
    final rows = <DebtRepayment>[];
    while (true) {
      final response = await _api.get(
        ApiEndpoints.debtRepayments,
        queryParameters: {'offset': rows.length, 'limit': 100},
      );
      final data = response.data as Map<String, dynamic>;
      if ((data['items'] as List<dynamic>).isEmpty &&
          rows.length < (data['total'] as int)) {
        throw const AppException(
          message: 'Danh sách đã thay đổi. Vui lòng tải lại.',
        );
      }
      rows.addAll(
        (data['items'] as List<dynamic>).map(
          (item) => DebtRepayment.fromJson(item as Map<String, dynamic>),
        ),
      );
      if (rows.length >= (data['total'] as int)) return rows;
    }
  }
}
