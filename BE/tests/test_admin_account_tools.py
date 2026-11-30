"""What the Admin can do to one account, and the small system tools (owner request 2026-11-30, second batch).

Before: an account locked for a while by wrong passwords could only wait (the account form changes the LOCKED status, which is
another thing), nobody could sign a person out of their devices, and a Staff who forgot their password had no help from the
Admin. The tools are checked here through the API, on accounts made for the test.
"""
from typing import get_args

import pytest

from app.core.config import get_settings
from app.integrations.mailer import get_mailer
from app.main import app
from tests.conftest import PASSWORD, login, make_account
from tests.test_api_orders import API, _sql

A = f"{API}/admin"
WHY = "Nhân viên báo quên mật khẩu"


@pytest.fixture
def admin(client):
    email = make_account("ADMIN")
    return {"Authorization": f"Bearer {login(client, email)['access_token']}"}


def _err(r):
    return r.json()["error"]["code"]


def _id(email):
    return _sql("select id from accounts where email=:e", e=email)


def _seen(client, admin, email, **params):
    r = client.get(f"{A}/accounts", headers=admin, params={"q": email, **params})
    assert r.status_code == 200, r.text
    return r.json()["items"]


def _lock_out(client, email):
    for _ in range(get_settings().max_failed_logins):       # fewer are needed when some were counted already
        if client.post(f"{API}/auth/login", json={"email": email, "password": "Wrong-pass-1"}).status_code == 423:
            break
    r = client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 423 and _err(r) == "ACCOUNT_TEMP_LOCKED"            # the right password is refused too now


def test_the_admin_sees_the_lock_of_wrong_passwords_and_lifts_it(client, admin):
    staff = make_account("STAFF")
    assert _seen(client, admin, staff)[0]["login_locked_until"] is None
    assert _seen(client, admin, staff, login_locked="true") == []
    assert client.post(f"{A}/accounts/{_id(staff)}/unlock-login", headers=admin, json={}).status_code == 409    # nothing to lift
    client.post(f"{API}/auth/login", json={"email": staff, "password": "Wrong-pass-1"})
    assert _seen(client, admin, staff)[0]["failed_login_count"] == 1            # counted before the lock, shown to the Admin

    _lock_out(client, staff)
    row = _seen(client, admin, staff, login_locked="true")[0]
    assert row["login_locked_until"] is not None and row["status"] == "ACTIVE"   # not the LOCKED status
    assert _seen(client, admin, staff, login_locked="false") == []

    other = {"Authorization": f"Bearer {login(client, make_account('MANAGER'))['access_token']}"}
    assert client.post(f"{A}/accounts/{_id(staff)}/unlock-login", headers=other, json={}).status_code == 403     # Admin only

    r = client.post(f"{A}/accounts/{_id(staff)}/unlock-login", headers=admin, json={"reason": "Nhân viên gọi báo"})
    assert r.status_code == 200 and r.json()["login_locked_until"] is None and r.json()["failed_login_count"] == 0
    assert login(client, staff)["access_token"]                                 # signs in at once
    assert _sql("""select reason from audit_logs where action='ACCOUNT_LOGIN_UNLOCK' and entity_id=:i""", i=_id(staff)) == "Nhân viên gọi báo"
    assert _err(client.post(f"{A}/accounts/{_id(staff)}/unlock-login", headers=admin, json={})) == "LOGIN_NOT_LOCKED"


def test_another_admin_locked_by_wrong_passwords_can_be_unlocked_but_not_changed(client, admin):
    """A locked Admin cannot help themselves; the rest of what touches an Admin account stays refused."""
    boss = make_account("ADMIN")
    _lock_out(client, boss)
    assert client.post(f"{A}/accounts/{_id(boss)}/unlock-login", headers=admin, json={}).status_code == 200
    token = login(client, boss)["access_token"]
    assert _err(client.post(f"{A}/accounts/{_id(boss)}/sessions/revoke", headers=admin, json={})) == "ADMIN_PROTECTED"
    assert _err(client.post(f"{A}/accounts/{_id(boss)}/password", headers=admin,
                            json={"new_password": "Another-pass-9", "password": PASSWORD, "reason": WHY})) == "ADMIN_PROTECTED"
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200   # still signed in


def test_the_admin_signs_an_account_out_of_every_device(client, admin):
    staff = make_account("STAFF")
    first, second = login(client, staff)["access_token"], login(client, staff)["access_token"]
    assert _seen(client, admin, staff)[0]["active_sessions"] == 2
    listed = client.get(f"{A}/accounts/{_id(staff)}/sessions", headers=admin).json()
    assert len(listed) == 2 and set(listed[0]) == {"created_at", "expires_at", "ip_address", "user_agent"}   # no token, no id

    r = client.post(f"{A}/accounts/{_id(staff)}/sessions/revoke", headers=admin, json={"reason": "Mất điện thoại"})
    assert r.status_code == 200 and r.json() == {"revoked": 2}
    for token in (first, second):
        assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert _seen(client, admin, staff)[0]["active_sessions"] == 0 and _seen(client, admin, staff)[0]["status"] == "ACTIVE"
    assert login(client, staff)["access_token"]                                 # the account itself is untouched
    assert _sql("select new_value->>'sessions' from audit_logs where action='ACCOUNT_SESSIONS_REVOKE' and entity_id=:i", i=_id(staff)) == "2"

    me = _sql("select id from accounts where id = (select account_id from auth_sessions order by created_at desc limit 1)")
    own = client.get(f"{API}/me", headers=admin).json()["id"]
    assert _err(client.post(f"{A}/accounts/{own}/sessions/revoke", headers=admin, json={})) == "SELF_CHANGE" and me


def test_the_admin_sends_the_reset_email_without_seeing_the_code(client, admin, mailbox):
    customer = make_account("CUSTOMER")
    r = client.post(f"{A}/accounts/{_id(customer)}/password-reset-email", headers=admin)
    assert r.status_code == 200, r.text
    assert "code" not in r.text.lower() or "msg_code" in r.text.lower()
    sent = [m for m in mailbox if m[0] == customer]
    assert len(sent) == 1 and "đặt lại mật khẩu" in sent[0][1].lower()
    again = client.post(f"{A}/accounts/{_id(customer)}/password-reset-email", headers=admin)     # the wait between two codes holds
    assert again.status_code == 429 and _err(again) == "OTP_RESEND_TOO_SOON"
    assert _sql("select count(*) from audit_logs where action='ACCOUNT_PASSWORD_RESET_MAIL' and entity_id=:i", i=_id(customer)) == 1

    locked = make_account("STAFF")
    assert client.patch(f"{A}/accounts/{_id(locked)}", headers=admin, json={"status": "LOCKED"}).status_code == 200
    assert _err(client.post(f"{A}/accounts/{_id(locked)}/password-reset-email", headers=admin)) == "ACCOUNT_NOT_ACTIVE"


def test_the_admin_sets_a_new_password_for_an_internal_account(client, admin, mailbox):
    staff = make_account("STAFF")
    old_token = login(client, staff)["access_token"]
    url = f"{A}/accounts/{_id(staff)}/password"
    new = "Fresh-pass-2026"
    assert _err(client.post(url, headers=admin, json={"new_password": new, "password": PASSWORD, "reason": "ngắn"})) == "REASON_REQUIRED"
    wrong = client.post(url, headers=admin, json={"new_password": new, "password": "not-mine", "reason": WHY})
    assert wrong.status_code == 403 and _err(wrong) == "PASSWORD_INCORRECT"
    assert _err(client.post(url, headers=admin, json={"new_password": "allletters", "password": PASSWORD, "reason": WHY})) == "WEAK_PASSWORD"
    assert login(client, staff)["access_token"]                                  # nothing changed so far
    assert _sql("select count(*) from audit_logs where action='ACCOUNT_PASSWORD_DENIED' and entity_id=:i", i=_id(staff)) == 1

    customer = make_account("CUSTOMER")                                          # a customer's password is never chosen for them
    assert _err(client.post(f"{A}/accounts/{_id(customer)}/password", headers=admin,
                            json={"new_password": new, "password": PASSWORD, "reason": WHY})) == "ROLE_NOT_ALLOWED"

    _lock_out(client, staff)                                                     # a new password lifts the lock as well
    r = client.post(url, headers=admin, json={"new_password": new, "password": PASSWORD, "reason": WHY})
    assert r.status_code == 200 and r.json()["active_sessions"] == 0 and r.json()["login_locked_until"] is None
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401      # signed out everywhere
    assert client.post(f"{API}/auth/login", json={"email": staff, "password": PASSWORD}).status_code == 401
    assert login(client, staff, new)["access_token"]
    assert any(m[0] == staff and "Mật khẩu" in m[1] for m in mailbox)            # the owner is told
    logged = _sql("select coalesce(new_value::text,'') || coalesce(reason,'') from audit_logs where action='ACCOUNT_PASSWORD_SET' and entity_id=:i",
                  i=_id(staff))
    assert WHY in logged and new not in logged                                   # the password is not in the log


def test_the_admin_corrects_the_name_and_phone_of_an_internal_account_only(client, admin):
    staff = make_account("STAFF")
    r = client.patch(f"{A}/accounts/{_id(staff)}", headers=admin, json={"full_name": "  Trần Thị B  ", "phone": "0901234567"})
    assert r.status_code == 200 and r.json()["full_name"] == "Trần Thị B" and r.json()["phone"] == "0901234567"
    assert r.json()["phone_verified"] is False
    assert _sql("select new_value->>'full_name' from audit_logs where action='ACCOUNT_UPDATE' and entity_id=:i", i=_id(staff)) == "Trần Thị B"
    assert client.patch(f"{A}/accounts/{_id(staff)}", headers=admin, json={"phone": None}).json()["phone"] is None
    assert client.patch(f"{A}/accounts/{_id(staff)}", headers=admin, json={"phone": "12"}).status_code == 422
    same = client.patch(f"{A}/accounts/{_id(staff)}", headers=admin, json={"status": "ACTIVE"})      # the old body still works
    assert same.status_code == 200 and same.json()["full_name"] == "Trần Thị B"

    customer = make_account("CUSTOMER")
    assert _err(client.patch(f"{A}/accounts/{_id(customer)}", headers=admin, json={"full_name": "Tên khác"})) == "PROFILE_NOT_EDITABLE"
    assert client.patch(f"{A}/accounts/{_id(customer)}", headers=admin, json={"status": "LOCKED"}).status_code == 200


def test_every_background_job_can_be_run_by_hand():
    """Three jobs added after the first five could not be named in `only` (the web list stopped at five too)."""
    from app.api.v1.admin import JobName, JobsRunIn
    from app.services.background_jobs import JOBS
    assert set(get_args(JobName)) == set(JOBS)
    assert JobsRunIn(confirm=True, only=list(JOBS)).only == list(JOBS)


def test_rate_limit_counters_are_cleared_and_the_test_mail_says_what_the_mail_server_did(client, admin, mailbox):
    from app.core.ratelimit import limiter
    limiter.hit("pytest_rule", "203.0.113.9", 5, 60)
    r = client.post(f"{A}/rate-limits/reset", headers=admin, json={"reason": "Xưởng bị chặn nhầm"})
    assert r.status_code == 200 and r.json()["cleared"] >= 1
    assert limiter.hit("pytest_rule", "203.0.113.9", 1, 60) == 0                 # counted from zero again
    assert _sql("select count(*) from audit_logs where action='RATE_LIMIT_RESET' and reason='Xưởng bị chặn nhầm'") >= 1

    own = client.get(f"{API}/me", headers=admin).json()["email"]
    ok = client.post(f"{A}/mail/test", headers=admin).json()
    assert ok["sent"] is True and ok["to"] == own and ok["error"] is None and any(m[0] == own for m in mailbox)

    class Refusing:
        def send(self, *a, **k):
            raise ConnectionRefusedError("mail server said no")

    app.dependency_overrides[get_mailer] = lambda: Refusing()
    try:
        bad = client.post(f"{A}/mail/test", headers=admin).json()
    finally:
        app.dependency_overrides.pop(get_mailer, None)
    assert bad["sent"] is False and "mail server said no" in bad["error"]
    assert client.post(f"{A}/mail/test", headers={"Authorization": f"Bearer {login(client, make_account('STAFF'))['access_token']}"}).status_code == 403


def test_the_admin_does_not_set_a_password_for_a_technician_using_the_desktop_app(client, admin):
    """2026-11-30 (owner): a new password signs the account out, so it waits while a technician's desktop app is connected
    (its agent key seen in the last APP_IN_USE_S seconds). Technicians only."""
    import secrets

    from app.services.accounts import APP_IN_USE_S
    from app.services.robot_link import AGENT_KEY_PREFIX, hash_key
    tech = make_account("TECHNICAL_STAFF")
    tid = _id(tech)
    robot = _sql("select id from robots order by id limit 1")
    key = AGENT_KEY_PREFIX + secrets.token_urlsafe(32)
    _sql("""insert into robot_agents (robot_id, key_hash, key_prefix, created_by, kind, account_id, instance_id, expires_at,
                                      last_seen_at)
            values (:r, :h, :p, :a, 'SESSION', :a, 'pytest-app', now() + interval '1 hour', now()) returning id""",
         r=robot, h=hash_key(key), p=key[:12], a=tid)
    url = f"{A}/accounts/{tid}/password"
    body = {"new_password": "Fresh-pass-2026", "password": PASSWORD, "reason": WHY}
    r = client.post(url, headers=admin, json=body)
    assert r.status_code == 409 and _err(r) == "TECHNICIAN_IN_APP", r.text
    assert r.json()["error"]["details"]["app_seen_at"] and r.json()["error"]["details"]["active_jobs"] == []
    assert login(client, tech)["access_token"]                                   # nothing changed

    staff = make_account("STAFF")                                                # other roles are not held back
    assert client.post(f"{A}/accounts/{_id(staff)}/password", headers=admin, json=body).status_code == 200

    _sql(f"update robot_agents set last_seen_at = now() - interval '{APP_IN_USE_S + 30} seconds' where account_id = :a returning id",
         a=tid)                                                                  # the app was closed a while ago
    r = client.post(url, headers=admin, json=body)
    assert r.status_code == 200, r.text
