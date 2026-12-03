// S2 (2026-12-03): a server that does not answer is not a signed-out technician, and an expired session does not stop the agent.
import 'package:flutter_test/flutter_test.dart';

import 'package:ai_vhrs_mobile/core/network/auth_interceptor.dart';
import 'package:ai_vhrs_mobile/features/auth/domain/models/auth_state.dart';
import 'package:ai_vhrs_mobile/features/tech/data/agent_process.dart';

const _me = AuthAuthenticated(userId: '4', email: 'tech@x.vn', fullName: 'T', role: 'TECHNICAL_STAFF');

void main() {
  test('only a refusal of the refresh token ends the session', () {
    for (final s in [400, 401, 403]) {
      expect(refreshRejected(s), isTrue, reason: '$s');
    }
    for (final s in [null, 429, 500, 502, 503, 504]) {
      expect(refreshRejected(s), isFalse, reason: '$s');      // no answer or a server error: keep the tokens
    }
  });

  test('the agent stops on a sign-out or another technician, not on an expired session', () {
    expect(agentMustStop(_me, const AuthUnauthenticated(), 'tech@x.vn'), isTrue);
    expect(agentMustStop(_me, const AuthError('dk.err.expired'), 'tech@x.vn'), isFalse);
    expect(agentMustStop(const AuthError('dk.err.expired'), const AuthUnauthenticated(), 'tech@x.vn'), isFalse);
    expect(agentMustStop(const AuthUnauthenticated(), _me, 'TECH@x.vn'), isFalse);            // the same one signs in again
    const other = AuthAuthenticated(userId: '9', email: 'other@x.vn', fullName: 'O', role: 'TECHNICAL_STAFF');
    expect(agentMustStop(const AuthUnauthenticated(), other, 'tech@x.vn'), isTrue);
    expect(agentMustStop(const AuthUnauthenticated(), other, null), isFalse);                  // no agent running
  });
}
