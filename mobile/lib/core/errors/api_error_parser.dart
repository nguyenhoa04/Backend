import 'package:dio/dio.dart';

import 'app_exception.dart';

/// Converts [DioException] instances into typed [AppException] subclasses.
class ApiErrorParser {
  ApiErrorParser._();

  static AppException parse(DioException error) {
    switch (error.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.sendTimeout:
      case DioExceptionType.receiveTimeout:
        return const TimeoutException();

      case DioExceptionType.connectionError:
        return NetworkException(
          message:
              'Cannot connect to ${error.requestOptions.uri.origin}. '
              'Check that the backend is running and your device is on the same '
              'Wi-Fi network. On iPhone, allow Local Network access for '
              'Smart Vending in Settings.',
        );

      case DioExceptionType.badResponse:
        return _parseResponse(error.response);

      case DioExceptionType.cancel:
        return const AppException(message: 'Request was cancelled.');

      default:
        return AppException(
          message: error.message ?? 'An unexpected error occurred.',
        );
    }
  }

  static AppException _parseResponse(Response? response) {
    final statusCode = response?.statusCode ?? 0;
    final data = response?.data;

    if (statusCode == 401) {
      return const UnauthorizedException();
    }

    String message = _fallbackMessageForStatus(statusCode);
    String? errorCode;

    if (data is Map<String, dynamic>) {
      if (data.containsKey('error') && data['error'] is Map<String, dynamic>) {
        final errorMap = data['error'] as Map<String, dynamic>;
        message = errorMap['message'] as String? ?? message;
        errorCode = errorMap['code'] as String?;
      } else if (data.containsKey('detail')) {
        final detail = data['detail'];
        if (detail is String) {
          message = detail;
        } else if (detail is List) {
          message = detail.map((item) => item.toString()).join('\n');
        }
      }
    } else if (data is String && data.trim().isNotEmpty) {
      message = data.trim();
    }

    if (statusCode == 409 &&
        message ==
            'Request with this Idempotency-Key is already being processed.') {
      errorCode = 'REQUEST_IN_PROGRESS';
    }

    if (errorCode == 'INSUFFICIENT_BALANCE_TO_UNLOCK') {
      final details =
          (data['error'] as Map<String, dynamic>)['details']
              as Map<String, dynamic>?;
      final required = details?['required'] ?? '50000';
      final balance = details?['balance'] ?? '0';
      message =
          'Số dư ví: $balance VND. Cần tối thiểu $required VND để mở tủ. Vui lòng nạp tiền vào ví rồi thử lại.';
    } else if (errorCode == 'WALLET_NOT_FOUND') {
      message = 'Bạn chưa có ví. Vui lòng tạo ví và nạp tiền trước khi mở tủ.';
    } else if (errorCode == 'UNPAID_ORDER_EXISTS') {
      message =
          'Bạn còn đơn hàng chưa thanh toán. Vui lòng nạp tiền và thanh toán đơn hàng trước khi mở tủ.';
    }

    return ApiException(
      message: message,
      errorCode: errorCode,
      statusCode: statusCode,
    );
  }

  static String _fallbackMessageForStatus(int statusCode) {
    if (statusCode >= 500) {
      return 'Server error. Please try again in a moment.';
    }
    if (statusCode == 404) {
      return 'Requested resource was not found.';
    }
    if (statusCode == 409) {
      return 'Request could not be completed because of a data conflict.';
    }
    if (statusCode == 422) {
      return 'Submitted data is invalid. Please review and try again.';
    }
    if (statusCode == 400) {
      return 'Request could not be processed.';
    }
    return 'Something went wrong.';
  }
}
