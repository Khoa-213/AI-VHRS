import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ai_vhrs_mobile/core/network/auth_interceptor.dart';
import 'package:ai_vhrs_mobile/core/storage/secure_storage_service.dart';

/// Tokens in memory only.
class _Storage extends SecureStorageService {
  String? access = 'old', refresh = 'r1';
  @override
  Future<String?> getAccessToken() async => access;
  @override
  Future<String?> getRefreshToken({Duration timeout = Duration.zero}) async => refresh;
  @override
  Future<void> saveAccessToken(String token) async => access = token;
  @override
  Future<void> saveRefreshToken(String token) async => refresh = token;
  @override
  Future<void> clearTokens() async => access = refresh = null;
}

/// The backend: /me refuses the expired token, /auth/refresh hands out a new one.
class _Backend implements HttpClientAdapter {
  final calls = <String>[];
  /// Status of /me with the new token.
  final int afterRefresh;
  _Backend({this.afterRefresh = 200});

  ResponseBody _json(int status, Object body) => ResponseBody.fromString(jsonEncode(body), status,
      headers: {Headers.contentTypeHeader: [Headers.jsonContentType]});

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    final auth = o.headers['Authorization'];
    calls.add('${o.path} $auth');
    if (o.path.contains('refresh')) return _json(200, {'access_token': 'new', 'refresh_token': 'r2'});
    if (auth == 'Bearer new') return afterRefresh == 200 ? _json(200, {'id': 4}) : _json(afterRefresh, {'error': {'code': 'FORBIDDEN'}});
    return _json(401, {'error': {'code': 'TOKEN_EXPIRED'}});
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  test('an expired access token is refreshed and the request retried, without hanging', () async {
    final storage = _Storage();
    final backend = _Backend();
    final dio = Dio(BaseOptions(baseUrl: 'https://example.test/api/v1'))..httpClientAdapter = backend;
    var expired = false;
    dio.interceptors.add(AuthInterceptor(storage: storage, dio: dio, onSessionExpired: () => expired = true));

    final r = await dio.get<Map<String, dynamic>>('/me').timeout(const Duration(seconds: 5));

    expect(r.data, {'id': 4});
    expect(storage.access, 'new');
    expect(storage.refresh, 'r2');
    expect(expired, isFalse);
    expect(backend.calls.last, '/me Bearer new');
  });

  test('a retry that fails too reports its own error instead of hanging, and keeps the new tokens', () async {
    final storage = _Storage();
    final dio = Dio(BaseOptions(baseUrl: 'https://example.test/api/v1'))..httpClientAdapter = _Backend(afterRefresh: 503);
    var expired = false;
    dio.interceptors.add(AuthInterceptor(storage: storage, dio: dio, onSessionExpired: () => expired = true));

    final err = await dio.get<Object>('/me').timeout(const Duration(seconds: 5)).then<Object?>((_) => null, onError: (Object e) => e);

    expect(err, isA<DioException>());
    expect((err as DioException).response?.statusCode, 503);
    expect(storage.access, 'new', reason: 'the refresh worked; only this request failed');
    expect(expired, isFalse);
  });
}
