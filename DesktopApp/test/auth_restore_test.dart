import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import 'package:ai_vhrs_mobile/core/storage/secure_storage_service.dart';
import 'package:ai_vhrs_mobile/features/auth/data/auth_repository.dart';
import 'package:ai_vhrs_mobile/features/auth/domain/models/auth_state.dart';
import 'package:ai_vhrs_mobile/features/auth/domain/models/user.dart';
import 'package:ai_vhrs_mobile/features/auth/presentation/auth_notifier.dart';

class _Storage extends SecureStorageService {
  @override
  Future<String?> getAccessToken() async => 'saved-token';
}

class _Repo implements AuthRepository {
  final Future<User> Function() profile;
  _Repo(this.profile);

  @override
  Future<User> getProfile() => profile();

  @override
  dynamic noSuchMethod(Invocation i) => throw UnimplementedError();
}

void main() {
  test('a restore that fails in an unexpected way ends on sign-in, not on the spinner', () async {
    final n = AuthNotifier(repository: _Repo(() async => throw const FormatException('bad profile')), storage: _Storage());
    await n.checkAuthStatus();
    expect(n.state, isA<AuthUnauthenticated>());
  });

  testWidgets('a restore that never answers ends on sign-in after the time limit', (tester) async {
    final n = AuthNotifier(repository: _Repo(() => Completer<User>().future), storage: _Storage());
    unawaited(n.checkAuthStatus());
    await tester.pump(AuthNotifier.restoreTimeout + const Duration(seconds: 1));
    expect(n.state, isA<AuthUnauthenticated>());
  });
}
