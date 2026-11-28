import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';

import '../constants/app_constants.dart';
import '../errors/api_error_parser.dart';
import '../storage/backend_config_storage.dart';
import '../storage/token_storage.dart';
import 'api_endpoints.dart';

/// Central HTTP client.
///
/// Every repository uses this to talk to the backend. It automatically:
/// * adds `Authorization: Bearer <access_token>` for authenticated calls,
/// * refreshes tokens once after a 401,
/// * retries the original request once after a successful refresh,
/// * prepends the API prefix to every path,
/// * converts [DioException] into typed app exceptions.
class ApiClient {
  late final Dio _dio;
  final TokenStorage _tokenStorage;
  final BackendConfigStorage _backendConfigStorage;
  Future<void> Function()? _onAuthExpired;

  ApiClient({
    required TokenStorage tokenStorage,
    required BackendConfigStorage backendConfigStorage,
    Dio? dio,
  }) : _tokenStorage = tokenStorage,
       _backendConfigStorage = backendConfigStorage {
    _dio =
        dio ??
        Dio(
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
          final baseUrl = await _backendConfigStorage.getBaseUrl();
          options.baseUrl = BackendConfigStorage.apiBaseUrl(baseUrl);

          final accessToken = await _tokenStorage.getAccessToken();
          final isAuthEndpoint = _isAuthEndpointWithoutBearer(options.path);
          if (accessToken != null &&
              accessToken.isNotEmpty &&
              options.extra['skipAuth'] != true &&
              !isAuthEndpoint) {
            options.headers['Authorization'] = 'Bearer $accessToken';
          }
          options.headers.remove('X-User-Id');

          debugPrint(
            '[API] ${options.method} ${options.uri} '
            'headers=${_redactedHeaders(options.headers)} '
            'data=${_redactedData(options.data)}',
          );
          handler.next(options);
        },
        onResponse: (response, handler) {
          debugPrint(
            '[API] ${response.requestOptions.method} ${response.requestOptions.uri} '
            '-> ${response.statusCode} data=${_redactedData(response.data)}',
          );
          handler.next(response);
        },
        onError: (error, handler) async {
          debugPrint(
            '[API][ERROR] ${error.requestOptions.method} ${error.requestOptions.uri} '
            'type=${error.type} message=${error.message} '
            'status=${error.response?.statusCode} '
            'data=${_redactedData(error.response?.data)}',
          );
          final cause = error.error;
          if (cause is SocketException) {
            debugPrint(
              '[API][SOCKET] message=${cause.message} '
              'osError=${cause.osError?.message} '
              'errno=${cause.osError?.errorCode} '
              'address=${cause.address?.address} port=${cause.port}',
            );
          }

          final shouldRefresh =
              error.response?.statusCode == 401 &&
              error.requestOptions.extra['skipAuthRefresh'] != true &&
              error.requestOptions.extra['retriedAfterRefresh'] != true &&
              !_isAuthEndpointWithoutBearer(error.requestOptions.path);

          if (shouldRefresh && await _refreshTokens()) {
            try {
              final response = await _retry(error.requestOptions);
              handler.resolve(response);
              return;
            } on DioException catch (retryError) {
              handler.next(retryError);
              return;
            }
          }

          handler.next(error);
        },
      ),
    );
  }

  void setAuthExpiredHandler(Future<void> Function() handler) {
    _onAuthExpired = handler;
  }

  Future<Response<dynamic>> get(
    String path, {
    Map<String, dynamic>? queryParameters,
    Map<String, dynamic>? headers,
  }) async {
    try {
      return await _dio.get(
        path,
        queryParameters: queryParameters,
        options: _options(headers),
      );
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Future<Response<dynamic>> post(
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
        options: _options(headers),
      );
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Future<Response<dynamic>> put(
    String path, {
    dynamic data,
    Map<String, dynamic>? headers,
  }) async {
    try {
      return await _dio.put(path, data: data, options: _options(headers));
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Future<Response<dynamic>> patch(
    String path, {
    dynamic data,
    Map<String, dynamic>? headers,
  }) async {
    try {
      return await _dio.patch(path, data: data, options: _options(headers));
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Future<Response<dynamic>> delete(
    String path, {
    Map<String, dynamic>? headers,
  }) async {
    try {
      return await _dio.delete(path, options: _options(headers));
    } on DioException catch (e) {
      throw ApiErrorParser.parse(e);
    }
  }

  Options? _options(Map<String, dynamic>? headers) {
    return headers == null ? null : Options(headers: headers);
  }

  Future<bool> _refreshTokens() async {
    final refreshToken = await _tokenStorage.getRefreshToken();
    if (refreshToken == null || refreshToken.isEmpty) {
      await _tokenStorage.clearAll();
      await _onAuthExpired?.call();
      return false;
    }

    final baseUrl = await _backendConfigStorage.getBaseUrl();
    final refreshDio = Dio(
      BaseOptions(
        baseUrl: BackendConfigStorage.apiBaseUrl(baseUrl),
        connectTimeout: AppConstants.connectTimeout,
        receiveTimeout: AppConstants.receiveTimeout,
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
      ),
    );

    try {
      final response = await refreshDio.post(
        ApiEndpoints.authRefresh,
        data: {'refresh_token': refreshToken},
        options: Options(extra: {'skipAuth': true, 'skipAuthRefresh': true}),
      );
      final data = response.data as Map<String, dynamic>;
      await _tokenStorage.updateTokens(
        accessToken: data['access_token'] as String,
        refreshToken: data['refresh_token'] as String,
      );
      return true;
    } on DioException {
      await _tokenStorage.clearAll();
      await _onAuthExpired?.call();
      return false;
    }
  }

  Future<Response<dynamic>> _retry(RequestOptions requestOptions) async {
    final accessToken = await _tokenStorage.getAccessToken();
    final headers = Map<String, dynamic>.from(requestOptions.headers)
      ..remove('X-User-Id');
    if (accessToken != null && accessToken.isNotEmpty) {
      headers['Authorization'] = 'Bearer $accessToken';
    }

    return _dio.fetch<dynamic>(
      requestOptions.copyWith(
        headers: headers,
        extra: {...requestOptions.extra, 'retriedAfterRefresh': true},
      ),
    );
  }

  Map<String, dynamic> _redactedHeaders(Map<String, dynamic> headers) {
    final copy = Map<String, dynamic>.from(headers);
    if (copy.containsKey('Authorization')) {
      copy['Authorization'] = 'Bearer ***';
    }
    return copy;
  }

  Object? _redactedData(Object? data) {
    if (data is Map) {
      return data.map((key, value) {
        final sensitive = {
          'password',
          'access_token',
          'refresh_token',
          'device_api_key',
          // FastAPI validation responses can echo a submitted password here.
          'input',
        }.contains(key.toString().toLowerCase());
        return MapEntry(key, sensitive ? '***' : _redactedData(value));
      });
    }
    if (data is List) {
      return data.map(_redactedData).toList();
    }
    return data;
  }

  bool _isAuthEndpointWithoutBearer(String path) {
    return {
      ApiEndpoints.authLogin,
      ApiEndpoints.authRegister,
      ApiEndpoints.authRefresh,
      ApiEndpoints.authLogout,
    }.contains(path);
  }
}
