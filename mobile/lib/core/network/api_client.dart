import 'package:flutter/foundation.dart';
import 'package:dio/dio.dart';

import '../constants/app_constants.dart';
import '../errors/api_error_parser.dart';
import '../errors/app_exception.dart';
import '../storage/backend_config_storage.dart';
import '../storage/token_storage.dart';

/// Central HTTP client.
///
/// Every repository uses this to talk to the backend. It automatically:
/// * adds the `X-User-Id` header from [TokenStorage],
/// * prepends the API prefix to every path,
/// * converts [DioException] into typed [AppException].
class ApiClient {
  late final Dio _dio;
  final TokenStorage _tokenStorage;
  final BackendConfigStorage _backendConfigStorage;

  ApiClient({
    required TokenStorage tokenStorage,
    required BackendConfigStorage backendConfigStorage,
  }) : _tokenStorage = tokenStorage,
       _backendConfigStorage = backendConfigStorage {
    _dio = Dio(
      BaseOptions(
        baseUrl: BackendConfigStorage.apiBaseUrl(AppConstants.baseUrl),
        connectTimeout: AppConstants.connectTimeout,
        receiveTimeout: AppConstants.receiveTimeout,
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
      ),
    );

    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) async {
          final userId = await _tokenStorage.getUserId();
          final baseUrl = await _backendConfigStorage.getBaseUrl();
          options.baseUrl = BackendConfigStorage.apiBaseUrl(baseUrl);
          if (userId != null) {
            options.headers['X-User-Id'] = userId;
          }
          if (kDebugMode) {
            debugPrint(
              '[API] ${options.method} ${options.uri} '
              'headers=${options.headers} data=${options.data}',
            );
          }
          handler.next(options);
        },
        onResponse: (response, handler) {
          if (kDebugMode) {
            debugPrint(
              '[API] ${response.requestOptions.method} ${response.requestOptions.uri} '
              '-> ${response.statusCode} data=${response.data}',
            );
          }
          handler.next(response);
        },
        onError: (error, handler) {
          if (kDebugMode) {
            debugPrint(
              '[API][ERROR] ${error.requestOptions.method} ${error.requestOptions.uri} '
              'type=${error.type} message=${error.message} '
              'status=${error.response?.statusCode} data=${error.response?.data}',
            );
          }
          handler.next(error);
        },
      ),
    );
  }

  // ── Convenience methods ──────────────────────────────────────

  Future<Response> get(
    String path, {
    Map<String, dynamic>? queryParameters,
    Map<String, dynamic>? headers,
  }) async {
    try {
      return await _dio.get(
        path,
        queryParameters: queryParameters,
        options: headers == null ? null : Options(headers: headers),
      );
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Future<Response> post(
    String path, {
    dynamic data,
    Map<String, dynamic>? queryParameters,
    Map<String, dynamic>? headers,
  }) async {
    try {
      return await _dio.post(
        path,
        data: data,
        queryParameters: queryParameters,
        options: headers == null ? null : Options(headers: headers),
      );
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Future<Response> put(
    String path, {
    dynamic data,
    Map<String, dynamic>? headers,
  }) async {
    try {
      return await _dio.put(
        path,
        data: data,
        options: headers == null ? null : Options(headers: headers),
      );
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Future<Response> delete(String path, {Map<String, dynamic>? headers}) async {
    try {
      return await _dio.delete(
        path,
        options: headers == null ? null : Options(headers: headers),
      );
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }
}
