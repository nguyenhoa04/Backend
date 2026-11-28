import 'package:dio/dio.dart';

import 'app_exception.dart';
import '../localization/app_vi.dart';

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
              'Không thể kết nối tới ${error.requestOptions.uri.origin}. '
              'Kiểm tra máy chủ đang chạy và thiết bị dùng cùng mạng Wi-Fi. '
              'Trên iPhone, hãy cấp quyền Mạng cục bộ cho Smart Vending trong Cài đặt.',
        );

      case DioExceptionType.badResponse:
        return _parseResponse(error.response, error.requestOptions.path);

      case DioExceptionType.cancel:
        return const AppException(message: 'Yêu cầu đã bị hủy.');

      default:
        return AppException(message: AppVi.errorMessage(error.message));
    }
  }

  static AppException _parseResponse(Response? response, String path) {
    final statusCode = response?.statusCode ?? 0;
    final data = response?.data;
    final route = Uri.tryParse(path)?.path ?? path;
    final isRegister = route.endsWith('/auth/register');
    final isLogin = route.endsWith('/auth/login');

    if (statusCode == 401) {
      if (isLogin) {
        return const UnauthorizedException(
          message: 'Email hoặc mật khẩu không đúng. Vui lòng kiểm tra lại.',
        );
      }
      return const UnauthorizedException();
    }

    String message = _fallbackMessageForStatus(statusCode);
    String? errorCode;
    Map<String, dynamic>? details;
    List<Map<String, dynamic>>? validationErrors;

    if (data is Map<String, dynamic>) {
      if (data.containsKey('error') && data['error'] is Map<String, dynamic>) {
        final errorMap = data['error'] as Map<String, dynamic>;
        if (errorMap['message'] is String) {
          message = errorMap['message'] as String;
        }
        errorCode = errorMap['code'] is String
            ? errorMap['code'] as String
            : null;
        details = errorMap['details'] is Map<String, dynamic>
            ? errorMap['details'] as Map<String, dynamic>
            : null;
        if (errorMap['details'] is List) {
          validationErrors = _validationErrors(errorMap['details'] as List);
        }
      } else if (data.containsKey('detail')) {
        final detail = data['detail'];
        if (detail is String) {
          message = detail;
        } else if (detail is List) {
          validationErrors = _validationErrors(detail);
        }
      }
    } else if (data is String && data.trim().isNotEmpty) {
      message = data.trim();
    }

    if (statusCode == 422) {
      if (validationErrors != null) {
        details = {'validation_errors': validationErrors};
      }
      if (isRegister || isLogin || validationErrors != null) {
        message = _validationMessage(validationErrors ?? []);
      }
    }

    if (isRegister) {
      message = switch (errorCode) {
        'DEMO_ACKNOWLEDGEMENTS_REQUIRED' =>
          'Vui lòng mở, đọc và tự chọn xác nhận ba tài liệu thử nghiệm bắt buộc.',
        'DEMO_DOCUMENT_STALE' =>
          'Tài liệu thử nghiệm vừa thay đổi. Vui lòng tải lại, đọc và chọn lại.',
        'ACADEMIC_DEMO_DISABLED' || 'DEMO_OFFICIAL_CONSENT_FORBIDDEN' =>
          'Chế độ xác nhận không khớp máy chủ. Vui lòng tải lại tài liệu đăng ký.',
        'ACADEMIC_DEMO_UNAVAILABLE' || 'ACADEMIC_DEMO_DOCUMENT_INVALID' =>
          'Môi trường hoặc tài liệu thử nghiệm chưa được xác minh. Vui lòng kiểm tra cấu hình Backend demo.',
        'ACCOUNT_CONSENT_REQUIRED' =>
          'Vui lòng đọc và xác nhận riêng Điều khoản sử dụng và Chính sách dữ liệu hiện hành.',
        'ACCOUNT_DOCUMENT_CHANGED' || 'ACCOUNT_POLICY_CHANGED' =>
          'Tài liệu đăng ký vừa thay đổi. Vui lòng tải lại, đọc và xác nhận phiên bản mới.',
        'ACCOUNT_POLICY_UNAVAILABLE' =>
          'Tài liệu đăng ký đang chờ phê duyệt và công bố. Chưa thể xác nhận để đăng ký.',
        'ACCOUNT_CONTENT_UNAVAILABLE' =>
          'Chưa thể xác minh tài liệu đăng ký. Vui lòng tải lại hoặc thử lại sau.',
        'ACCOUNT_CONSENT_INACTIVE' =>
          'Lựa chọn trong bản dự thảo không phải đồng ý có hiệu lực. Vui lòng tải lại tài liệu.',
        'TERMS_NOT_APPROVED' =>
          'Chưa có Thỏa thuận mua hàng & công nợ được phê duyệt.',
        'TERMS_VERSION_STALE' =>
          'Thỏa thuận mua hàng & công nợ vừa thay đổi. Vui lòng tải lại và đọc phiên bản mới.',
        'TERMS_CONTENT_MISMATCH' || 'TERMS_CONTENT_HASH_REQUIRED' =>
          'Chưa xác minh đúng nội dung Thỏa thuận mua hàng & công nợ. Vui lòng tải lại tài liệu.',
        'TERMS_CONTENT_UNAVAILABLE' =>
          'Chưa thể tải hoặc xác minh Thỏa thuận mua hàng & công nợ. Vui lòng thử lại sau.',
        _ => switch (message) {
          'A user with this email already exists.' =>
            'Email này đã được đăng ký. Vui lòng đăng nhập hoặc dùng email khác.',
          'A user with this phone number already exists.' =>
            'Số điện thoại này đã được đăng ký. Vui lòng kiểm tra lại.',
          _ => message,
        },
      };
    }

    if (statusCode == 409 &&
        message ==
            'Request with this Idempotency-Key is already being processed.') {
      errorCode = 'REQUEST_IN_PROGRESS';
    }

    if (errorCode == 'INSUFFICIENT_BALANCE_TO_UNLOCK') {
      final minimum = details?['minimum_balance'] ?? details?['required'];
      final balance = details?['wallet_balance'] ?? details?['balance'];
      message =
          '${balance == null ? '' : 'Số dư ví: ${_money(balance)}. '}'
          '${minimum == null ? 'Số dư ví chưa đủ mức tối thiểu để mở tủ.' : 'Cần tối thiểu ${_money(minimum)} để mở tủ.'} '
          'Vui lòng nạp tiền rồi thử lại.';
    } else if (errorCode == 'OUTSTANDING_DEBT') {
      message =
          'Bạn còn công nợ. Vui lòng nạp tiền để trả nợ trước khi mở tủ mới.';
    } else if (errorCode == 'TERMS_ACCEPTANCE_REQUIRED') {
      message =
          'Vui lòng đọc và đồng ý với điều khoản hiện tại trước khi mua hàng.';
    } else if (errorCode == 'WALLET_NOT_FOUND') {
      message = 'Bạn chưa có ví. Vui lòng tạo ví và nạp tiền trước khi mở tủ.';
    } else if (errorCode == 'UNPAID_ORDER_EXISTS') {
      message =
          'Bạn còn đơn hàng chưa thanh toán. Vui lòng nạp tiền và kiểm tra đơn hàng, công nợ.';
    }

    return ApiException(
      message: AppVi.errorMessage(
        message,
        code: errorCode,
        fallback: _fallbackMessageForStatus(statusCode),
      ),
      errorCode: errorCode,
      statusCode: statusCode,
      details: details,
    );
  }

  static String _money(Object value) {
    final amount = num.tryParse(value.toString());
    return amount == null ? 'chưa xác minh' : AppVi.money(amount);
  }

  /// Keep useful field paths without retaining Pydantic's raw input (which may
  /// contain the password). Never stringify a complete validation response.
  static List<Map<String, dynamic>> _validationErrors(List errors) => [
    for (final item in errors)
      if (item is Map)
        {
          if (item['loc'] is List)
            'loc': (item['loc'] as List)
                .where((part) => part is String || part is int)
                .toList(),
          if (item['type'] is String) 'type': item['type'],
          if (item['ctx'] is Map)
            'ctx': {
              for (final key in ['min_length', 'max_length'])
                if (item['ctx'][key] is num) key: item['ctx'][key],
            },
        },
  ];

  static String _validationMessage(List<Map<String, dynamic>> errors) {
    const fallback =
        'Thông tin đăng nhập hoặc đăng ký chưa hợp lệ. Vui lòng kiểm tra lại.';
    if (errors.isEmpty) return fallback;
    final messages = <String>{};
    for (final error in errors) {
      final loc = error['loc'] is List ? error['loc'] as List : const [];
      final type = error['type'];
      final ctx = error['ctx'] is Map ? error['ctx'] as Map : const {};
      if (loc.contains('demo_acknowledgements')) {
        messages.add(
          'Xác nhận thử nghiệm chưa hợp lệ. Vui lòng tải lại, đọc và tự chọn ba tài liệu demo bắt buộc.',
        );
      } else if (loc.contains('account_consents')) {
        messages.add(
          'Tài liệu hoặc lựa chọn xác nhận đăng ký chưa hợp lệ. Vui lòng tải lại và xác nhận tài liệu hiện hành.',
        );
      } else if (loc.contains('terms_version') ||
          loc.contains('displayed_content_hash')) {
        messages.add(
          'Phiên bản hoặc mã xác minh Thỏa thuận mua hàng & công nợ chưa hợp lệ. Vui lòng tải lại tài liệu.',
        );
      } else if (loc.contains('email')) {
        messages.add(
          type == 'missing'
              ? 'Vui lòng nhập email.'
              : 'Email không hợp lệ. Vui lòng nhập địa chỉ dạng ten@tenmien.com.',
        );
      } else if (loc.contains('full_name')) {
        messages.add(switch (type) {
          'missing' => 'Vui lòng nhập họ và tên.',
          'string_too_short' =>
            'Họ và tên cần ít nhất ${ctx['min_length'] ?? 2} ký tự.',
          'string_too_long' =>
            'Họ và tên không được quá ${ctx['max_length'] ?? 255} ký tự.',
          _ => 'Họ và tên chưa hợp lệ. Vui lòng kiểm tra lại.',
        });
      } else if (loc.contains('password')) {
        messages.add(switch (type) {
          'missing' => 'Vui lòng nhập mật khẩu.',
          'string_too_short' =>
            'Mật khẩu cần ít nhất ${ctx['min_length'] ?? 8} ký tự.',
          'string_too_long' =>
            'Mật khẩu không được quá ${ctx['max_length'] ?? 128} ký tự.',
          _ => 'Mật khẩu chưa hợp lệ. Vui lòng kiểm tra lại.',
        });
      } else if (loc.contains('phone_number')) {
        messages.add(
          type == 'string_too_long'
              ? 'Số điện thoại không được quá ${ctx['max_length'] ?? 20} ký tự.'
              : 'Số điện thoại chưa hợp lệ. Vui lòng kiểm tra lại.',
        );
      } else {
        messages.add(fallback);
      }
    }
    return messages.join('\n');
  }

  static String _fallbackMessageForStatus(int statusCode) {
    if (statusCode >= 500) {
      return 'Máy chủ gặp lỗi. Vui lòng thử lại sau.';
    }
    if (statusCode == 404) {
      return 'Không tìm thấy dữ liệu được yêu cầu.';
    }
    if (statusCode == 409) {
      return 'Dữ liệu có xung đột. Vui lòng tải lại và thử lại.';
    }
    if (statusCode == 422) {
      return 'Thông tin gửi lên chưa hợp lệ. Vui lòng kiểm tra và thử lại.';
    }
    if (statusCode == 400) {
      return 'Không thể xử lý yêu cầu. Vui lòng kiểm tra lại.';
    }
    if (statusCode == 403) return 'Bạn không có quyền thực hiện thao tác này.';
    return 'Đã xảy ra lỗi. Vui lòng thử lại.';
  }
}
