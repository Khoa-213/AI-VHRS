import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:logger/logger.dart';

import '../storage/secure_storage_service.dart';
import '../constants/api_constants.dart';

/// Dio interceptor that attaches JWT Bearer tokens to outgoing requests
/// and handles automatic token refresh on 401 responses.
class AuthInterceptor extends QueuedInterceptor {
  final SecureStorageService _storage;
  final Dio _dio;
  final Logger _logger = Logger(printer: PrettyPrinter(methodCount: 0));

  /// Called when the refresh token is rejected too, so the app can sign out.
  final void Function()? onSessionExpired;

  bool _isRefreshing = false;

  AuthInterceptor({
    required SecureStorageService storage,
    required Dio dio,
    this.onSessionExpired,
  })  : _storage = storage,
        _dio = dio;

  /// Endpoints that never carry a bearer token and never trigger a refresh.
  static const _publicPaths = [
    ApiConstants.login,
    ApiConstants.refreshToken,
    ApiConstants.passwordResetRequest,
  ];

  static bool _isPublic(String path) => _publicPaths.any(path.contains);

  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) async {
    if (_isPublic(options.path)) return handler.next(options);

    final token = await _storage.getAccessToken();
    if (token != null && token.isNotEmpty) {
      options.headers['Authorization'] = 'Bearer $token';
    }

    _logger.d('→ ${options.method} ${options.uri}');
    handler.next(options);
  }

  @override
  void onResponse(Response response, ResponseInterceptorHandler handler) {
    _logger.d('← ${response.statusCode} ${response.requestOptions.uri}');
    handler.next(response);
  }

  @override
  void onError(DioException err, ErrorInterceptorHandler handler) async {
    // A 401 from login means wrong password, not an expired session.
    if (err.response?.statusCode == 401 && !_isRefreshing && !_isPublic(err.requestOptions.path)) {
      _isRefreshing = true;

      DioException? unavailable;
      try {
        final (refreshed, failure) = await _attemptTokenRefresh();
        unavailable = failure;
        if (refreshed) {
          // Retry the original request with the new token
          final newToken = await _storage.getAccessToken();
          final options = err.requestOptions;
          options.headers['Authorization'] = 'Bearer $newToken';

          // Not `_dio.fetch`: this is a QueuedInterceptor, so a request sent through `_dio` from inside onError waits for
          // this onError to finish, which waits for it: the app hung on "restoring the session" whenever the saved access
          // token had expired. The retry goes out on its own Dio (same connection pool) and skips the queue.
          _isRefreshing = false;
          try {
            return handler.resolve(await _retryDio().fetch(options));
          } on DioException catch (retryErr) {
            return handler.next(retryErr);       // the new token works; this request failed for its own reason
          }
        }
      } catch (e) {
        _logger.e('Token refresh failed', error: e);
      }

      _isRefreshing = false;
      if (unavailable != null) {
        // S2 (2026-12-03): the server did not answer the refresh (timeout, no connection, 5xx). That is not an expired
        // session: the tokens stay and the next request tries again. On 3/12 a backend that hung for two minutes signed the
        // technician out, and signing out stopped the agent in the middle of a REAL run.
        return handler.next(unavailable);
      }
      // The server refused the refresh token: clear stored tokens, the user must sign in again
      await _storage.clearTokens();
      onSessionExpired?.call();
    }

    handler.next(err);
  }

  /// A Dio without this interceptor, for the one retry after a refresh.
  Dio _retryDio() => Dio(BaseOptions(
        baseUrl: ApiConstants.baseUrl,
        connectTimeout: ApiConstants.connectTimeout,
        receiveTimeout: ApiConstants.receiveTimeout,
        sendTimeout: ApiConstants.sendTimeout,
      ))
        ..httpClientAdapter = _dio.httpClientAdapter;

  /// Attempts to refresh the access token using the stored refresh token: (true, null) when refreshed; (false, null) when the
  /// server refused it (or there is none): the session is over; (false, error) when the server could not be asked or answered
  /// with a server error: the session may well still be valid.
  Future<(bool, DioException?)> _attemptTokenRefresh() async {
    final refreshToken = await _storage.getRefreshToken();
    if (refreshToken == null || refreshToken.isEmpty) {
      return (false, null);
    }

    try {
      // Use a separate Dio instance to avoid interceptor loop
      final refreshDio = Dio(BaseOptions(
        baseUrl: ApiConstants.baseUrl,
        connectTimeout: ApiConstants.connectTimeout,
        receiveTimeout: ApiConstants.receiveTimeout,
      ));
      refreshDio.httpClientAdapter = _dio.httpClientAdapter;
      final response = await refreshDio.post(
        ApiConstants.refreshToken,
        data: {'refresh_token': refreshToken},
      );

      if (response.statusCode == 200) {
        final data = response.data as Map<String, dynamic>;
        final newAccessToken = data['access_token'] as String;
        final newRefreshToken = data['refresh_token'] as String?;

        await _storage.saveAccessToken(newAccessToken);
        if (newRefreshToken != null) {
          await _storage.saveRefreshToken(newRefreshToken);
        }

        _logger.i('Token refreshed successfully');
        return (true, null);
      }
    } on DioException catch (e) {
      _logger.e('Token refresh request failed', error: e);
      if (!refreshRejected(e.response?.statusCode)) return (false, e);
    } catch (e) {
      _logger.e('Token refresh request failed', error: e);
    }

    return (false, null);
  }
}

/// S2: answers of `/auth/refresh` that end the session. Anything else (no answer, timeout, 5xx, 429) leaves it as it is.
bool refreshRejected(int? status) => status == 400 || status == 401 || status == 403 || status == 404 || status == 422;
