import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/errors/api_error_parser.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'helpers/debt_fakes.dart';

AppException parse(
  Object? data, {
  int status = 422,
  String path = '/auth/register',
}) {
  final options = RequestOptions(path: path);
  return ApiErrorParser.parse(
    DioException(
      requestOptions: options,
      type: DioExceptionType.badResponse,
      response: Response(
        requestOptions: options,
        statusCode: status,
        data: data,
      ),
    ),
  );
}

Map<String, dynamic> authResponse() => {
  'access_token': 'TEST-ACCESS',
  'refresh_token': 'TEST-REFRESH',
  'expires_at': '2026-10-22T12:00:00Z',
  'user': {
    'id': 'TEST-USER',
    'email': 'test@example.com',
    'full_name': 'TEST User',
    'phone_number': null,
    'role': 'user',
    'status': 'active',
    'created_at': '2026-10-22T10:00:00Z',
    'updated_at': '2026-10-22T10:00:00Z',
  },
};

void main() {
  test(
    'Unknown English wallet validation becomes Vietnamese and retains code and details',
    () {
      final error = parse({
        'error': {
          'code': 'LIMIT_EXCEEDED',
          'message': 'Existing wallet message',
          'details': {'limit': 100},
        },
      }, path: '/wallets/users/TEST/topup');
      expect(
        error.message,
        'Thông tin gửi lên chưa hợp lệ. Vui lòng kiểm tra và thử lại.',
      );
      expect(error.errorCode, 'LIMIT_EXCEEDED');
      expect(error.details, {'limit': 100});
    },
  );
  test(
    'Actual running Backend validation envelope preserves all four field errors in Vietnamese',
    () {
      final fixture =
          jsonDecode(
                File(
                  'test/fixtures/registration_validation_422.json',
                ).readAsStringSync(),
              )
              as Map<String, dynamic>;
      final error = parse(fixture['response']);
      expect(error.statusCode, 422);
      expect(error.errorCode, 'validation_error');
      expect(error.message, contains('Email không hợp lệ'));
      expect(error.message, contains('Họ và tên cần ít nhất 2 ký tự'));
      expect(error.message, contains('Số điện thoại không được quá 20 ký tự'));
      expect(error.message, contains('Mật khẩu cần ít nhất 8 ký tự'));
      expect(error.message, isNot(contains('Request validation failed')));
      expect(error.details!['validation_errors'], hasLength(4));
    },
  );

  for (final legacy in [false, true]) {
    test(
      'Validation format $legacy never displays or retains submitted password',
      () {
        final rows = [
          {
            'loc': ['body', 'password'],
            'type': 'string_too_long',
            'ctx': {'max_length': 128},
            'input': 'SECRET_PASSWORD_SENTINEL',
          },
          {
            'loc': ['body', 'account_consents', 'privacy', 'confirmed'],
            'type': 'bool_type',
            'input': 'SECRET_CONSENT_SENTINEL',
          },
        ];
        final error = parse(
          legacy
              ? {'detail': rows}
              : {
                  'error': {
                    'code': 'validation_error',
                    'message': 'Request validation failed.',
                    'details': rows,
                  },
                },
        );
        expect(error.message, contains('Mật khẩu không được quá 128 ký tự'));
        expect(
          error.message,
          contains('Vui lòng tải lại và xác nhận tài liệu hiện hành'),
        );
        expect('${error.message}${error.details}', isNot(contains('SENTINEL')));
        expect(error.details!['validation_errors'], hasLength(2));
      },
    );
  }

  test(
    'Missing fields, invalid agreement proof and unknown response stay safe and readable',
    () {
      final error = parse({
        'detail': [
          for (final field in ['email', 'full_name', 'password'])
            {
              'loc': ['body', field],
              'type': 'missing',
            },
          {
            'loc': ['body', 'displayed_content_hash'],
            'type': 'string_pattern_mismatch',
          },
        ],
      });
      expect(error.message, contains('Vui lòng nhập email'));
      expect(error.message, contains('Vui lòng nhập họ và tên'));
      expect(error.message, contains('Vui lòng nhập mật khẩu'));
      expect(error.message, contains('mã xác minh Thỏa thuận'));
      expect(
        parse({
          'detail': ['unsupported', null],
        }).message,
        contains('chưa hợp lệ'),
      );
      expect(
        parse('Request validation failed.').message,
        contains('chưa hợp lệ'),
      );
    },
  );

  test('Login rejection and duplicate signup have Vietnamese messages', () {
    expect(
      parse(null, status: 401, path: '/api/v1/auth/login').message,
      contains('Email hoặc mật khẩu không đúng'),
    );
    expect(
      parse({
        'detail': 'A user with this email already exists.',
      }, status: 409).message,
      contains('Email này đã được đăng ký'),
    );
  });

  test(
    'Consent errors remain errors; they never authorize a stale or unapproved document',
    () {
      for (final code in [
        'ACCOUNT_DOCUMENT_CHANGED',
        'TERMS_VERSION_STALE',
        'TERMS_NOT_APPROVED',
        'ACCOUNT_POLICY_UNAVAILABLE',
      ]) {
        final error = parse({
          'error': {
            'code': code,
            'message': 'English server message',
            'details': null,
          },
        }, status: 409);
        expect(error.errorCode, code);
        expect(error.statusCode, 409);
        expect(error.message, isNot(contains('English server message')));
      }
    },
  );

  test(
    'AuthRepository sends Backend field names and independent active consent proofs',
    () async {
      final api = RecordingApi()..respond = (_, _, _) async => authResponse();
      final repo = AuthRepository(api: api);
      final decision = {
        'version': 'TEST-v1',
        'document_sha256': 'a' * 64,
        'confirmed': true,
      };
      final evidence = {
        'generation': 1,
        'terms': decision,
        'privacy': decision,
      };
      await repo.register(
        email: 'test@example.com',
        fullName: 'TEST User',
        password: 'TestOnly123',
        accountConsents: evidence,
        termsVersion: 'TEST-purchase',
        displayedContentHash: 'b' * 64,
      );
      expect(api.calls.last.path, '/auth/register');
      expect(api.calls.last.data, {
        'email': 'test@example.com',
        'full_name': 'TEST User',
        'password': 'TestOnly123',
        'account_consents': evidence,
        'terms_version': 'TEST-purchase',
        'displayed_content_hash': 'b' * 64,
      });
      await repo.register(
        email: 'test@example.com',
        fullName: 'TEST User',
        password: 'TestOnly123',
      );
      final previewPayload = api.calls.last.data as Map;
      expect(
        previewPayload.keys,
        unorderedEquals(['email', 'full_name', 'password']),
      );
      await repo.login(email: 'test@example.com', password: 'TestOnly123');
      expect(api.calls.last.path, '/auth/login');
      expect(api.calls.last.data, {
        'email': 'test@example.com',
        'password': 'TestOnly123',
      });
    },
  );
}
