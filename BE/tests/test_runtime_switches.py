"""The Admin's run-time switches (owner request 2026-11-30): modes and on/off flags that used to be changed only in the
server's environment.

The overrides of these tests are kept IN MEMORY (`MemoryStore`): the test database may be the shared one, and a test must
never flip the payment mode or the SMS provider of a deployment that reads the same rows. The database store itself is
checked with a prefix of its own, which no running server reads.
"""
import pytest
from sqlalchemy import text

from app.core import runtime_switches as rs
from app.core.config import env_settings, get_settings
from app.db.session import _factory
from app.integrations import sms as sms_mod
from tests.conftest import PASSWORD, auth, login, make_account
from tests.test_api_orders import API, _sql

A = f"{API}/admin"
WHY = "Bật thử trên môi trường kiểm thử"


@pytest.fixture
def switches():
    """Overrides in memory for this test, gone afterwards."""
    mem = rs.MemoryStore()
    old = rs.use_store(mem)
    yield mem
    rs.use_store(old)


@pytest.fixture
def admin(client):
    email = make_account("ADMIN")
    return {"Authorization": f"Bearer {login(client, email)['access_token']}"}


def _err(r):
    return r.json()["error"]["code"]


def _row(client, admin, key):
    return next(s for s in client.get(f"{A}/runtime-switches", headers=admin).json() if s["key"] == key)


def _put(client, admin, key, value, **kw):
    return client.put(f"{A}/runtime-switches/{key}", headers=admin, json={"value": value, **kw})


# ---------------------------------------------------------------------------------------------- the layer itself
def test_without_an_override_the_environment_decides_and_an_override_is_seen_by_every_reader(switches):
    assert get_settings() is env_settings()                               # nothing overridden: the very same object
    assert env_settings().carrier_mode == "mock" and rs.value("sms_text_notifications_enabled") is False
    switches.save(None, "carrier_mode", "sandbox", None)
    switches.save(None, "sms_text_notifications_enabled", True, None)
    switches.save(None, "not_a_switch", "x", None)                        # a row nobody knows is ignored
    switches.save(None, "payment_mode", "everything", None)               # and so is a value that is not one of the choices
    rs.invalidate()
    s = get_settings()
    assert s.carrier_mode == "sandbox" and s.payment_mode == env_settings().payment_mode
    assert s.jwt_secret == env_settings().jwt_secret and s.sqlalchemy_url == env_settings().sqlalchemy_url   # the rest untouched
    assert rs.value("sms_text_notifications_enabled") is True and env_settings().carrier_mode == "mock"
    from app.integrations import carrier
    assert carrier.mode_label() == "SANDBOX"                              # an existing reader, unchanged, sees the override
    switches.rows.clear()
    rs.invalidate()
    assert get_settings() is env_settings() and carrier.mode_label() == "MOCK"


def test_the_database_store_reads_back_what_it_wrote():
    store = rs.DbStore(prefix="pytest_runtime.")                          # a prefix no server reads
    try:
        with _factory()() as s:
            store.save(s, "enable_docs", False, None)
            store.save(s, "sms_mode", "speedsms", None)
            store.save(s, "enable_docs", True, None)                      # written twice: one row, the last value
            s.commit()
        got = store.load()
        assert {k: v["value"] for k, v in got.items()} == {"enable_docs": True, "sms_mode": "speedsms"}
        assert got["sms_mode"]["updated_at"] is not None
        with _factory()() as s:
            store.delete(s, "enable_docs")
            s.commit()
        assert set(store.load()) == {"sms_mode"}
    finally:
        with _factory()() as s:
            s.execute(text("delete from system_settings where key like 'pytest\\_runtime.%'"))
            s.commit()


# ---------------------------------------------------------------------------------------------- the Admin's screen
def test_the_admin_sees_every_switch_with_the_servers_value(client, admin, switches):
    rows = {s["key"]: s for s in client.get(f"{A}/runtime-switches", headers=admin).json()}
    assert set(rows) == set(rs.SWITCHES)
    jobs, pay, text_sms = rows["background_jobs_enabled"], rows["payment_mode"], rows["sms_text_notifications_enabled"]
    assert jobs["kind"] == "bool" and jobs["sensitive"] is False and jobs["overridden"] is False
    assert jobs["value"] == jobs["server_value"] == env_settings().background_jobs_enabled
    assert pay["kind"] == "choice" and pay["sensitive"] is True and [o["value"] for o in pay["options"]] == ["mock", "sandbox", "live"]
    assert text_sms["value"] is False and text_sms["server_value"] is False       # text SMS to customers: off until switched on
    assert client.get(f"{A}/runtime-switches", headers=auth(client, "MANAGER")).status_code == 403   # the Admin's alone
    assert _err(_put(client, admin, "jwt_secret", "x")) == "SWITCH_NOT_FOUND"     # nothing else of the settings is reachable


def test_an_ordinary_switch_changes_at_once_and_goes_back_to_the_servers_value(client, admin, switches):
    assert client.get("/docs").status_code == 200
    r = _put(client, admin, "enable_docs", False)
    assert r.status_code == 200 and r.json()["value"] is False and r.json()["overridden"] is True and r.json()["updated_by_name"]
    for path in ("/docs", "/redoc", "/openapi.json"):                     # closed now, without a restart
        assert client.get(path).status_code == 404
    assert client.get(f"{API}/health").status_code == 200                 # only the documentation
    assert _err(_put(client, admin, "enable_docs", "no")) == "INVALID_SWITCH_VALUE"
    back = client.post(f"{A}/runtime-switches/enable_docs/reset", headers=admin, json={})
    assert back.status_code == 200 and back.json()["overridden"] is False and back.json()["value"] == env_settings().enable_docs
    assert client.get("/docs").status_code == 200
    acts = _sql("""select array_agg(action order by id) from audit_logs where entity_type='system_setting'
                   and new_value->>'key'='enable_docs' and actor_id=(select id from accounts order by id desc limit 1)""")
    assert acts == ["RUNTIME_SWITCH_UPDATE", "RUNTIME_SWITCH_RESET"]


def test_a_switch_about_money_needs_the_password_again_and_a_reason(client, admin, switches):
    other = make_account("ADMIN")
    other_id = _sql("select id from accounts where email=:e", e=other)
    assert _err(_put(client, admin, "allow_test_payments", False)) == "REASON_REQUIRED"
    assert _err(_put(client, admin, "allow_test_payments", False, reason="ngắn")) == "REASON_REQUIRED"
    wrong = _put(client, admin, "allow_test_payments", False, reason=WHY, password="not-my-password")
    assert wrong.status_code == 403 and _err(wrong) == "PASSWORD_INCORRECT"
    assert _err(_put(client, admin, "allow_test_payments", False, reason=WHY)) == "PASSWORD_INCORRECT"      # no password at all
    assert _row(client, admin, "allow_test_payments")["overridden"] is False                                # nothing changed
    assert _sql("select count(*) from audit_logs where action='RUNTIME_SWITCH_DENIED' and new_value->>'key'='allow_test_payments'") >= 2

    ok = _put(client, admin, "allow_test_payments", False, reason=WHY, password=PASSWORD)
    assert ok.status_code == 200 and ok.json()["value"] is False and ok.json()["overridden"] is True
    from app.integrations import payment_gateway as gw
    assert gw.allows_test_payments() is False                             # in force for the payment code at once
    told = _sql("select body from notifications where account_id=:a and type='SYSTEM' order by id desc limit 1", a=other_id)
    assert "Cho phép thanh toán thử" in told and "tắt" in told and WHY in told              # the other Admins are told
    # going back to the server's value is a change about money too
    assert _err(client.post(f"{A}/runtime-switches/allow_test_payments/reset", headers=admin, json={"reason": WHY})) == "PASSWORD_INCORRECT"
    assert client.post(f"{A}/runtime-switches/allow_test_payments/reset", headers=admin,
                       json={"reason": WHY, "password": PASSWORD}).json()["overridden"] is False


def test_a_mode_the_server_has_no_keys_for_is_refused(client, admin, switches, monkeypatch):
    env = env_settings()
    body = {"reason": WHY, "password": PASSWORD}
    for name in ("vnpay_tmn_code", "vnpay_hash_secret", "momo_partner_code", "momo_access_key", "momo_secret_key",
                 "ghn_token", "ghn_shop_id", "esms_api_key", "speedsms_access_token", "speedsms_2fa_app_id"):
        monkeypatch.setattr(env, name, None)
    for key, value in (("payment_mode", "sandbox"), ("payment_mode", "live"), ("carrier_mode", "live"), ("sms_mode", "esms"),
                       ("sms_mode", "speedsms"), ("sms_mode", "speedsms2fa")):
        r = _put(client, admin, key, value, **body)
        assert r.status_code == 409 and _err(r) == "SWITCH_NOT_AVAILABLE", (key, value, r.text)
    options = {o["value"]: o for o in _row(client, admin, "payment_mode")["options"]}
    assert options["mock"]["available"] is True and options["live"]["available"] is False and "khoá" in options["live"]["why"]
    assert _put(client, admin, "payment_mode", "mock", **body).status_code == 200            # the mock needs nothing

    # keys of the gateway's TEST environment: sandbox is fine, "live" on them would call test payments real money
    monkeypatch.setattr(env, "vnpay_tmn_code", "TMN1")
    monkeypatch.setattr(env, "vnpay_hash_secret", "secret")
    monkeypatch.setattr(env, "vnpay_pay_url", "https://sandbox.vnpayment.vn/paymentv2/vpcpay.html")
    assert _put(client, admin, "payment_mode", "sandbox", **body).status_code == 200
    live = _put(client, admin, "payment_mode", "live", **body)
    assert _err(live) == "SWITCH_NOT_AVAILABLE" and "môi trường thử" in live.json()["error"]["message"]
    assert get_settings().payment_mode == "sandbox"
    # with the real endpoint configured, live is offered and sandbox on that endpoint is refused
    monkeypatch.setattr(env, "vnpay_pay_url", "https://pay.vnpay.vn/vpcpay.html")
    assert _put(client, admin, "payment_mode", "live", **body).status_code == 200 and get_settings().payment_mode == "live"
    assert _err(_put(client, admin, "payment_mode", "sandbox", **body)) == "SWITCH_NOT_AVAILABLE"


def test_text_sms_to_customers_is_off_until_the_admin_switches_it_on(client, admin, switches):
    assert sms_mod.text_notifications_on() is False and sms_mod.can_send_text() is False       # nothing is tried, nothing fails
    r = _put(client, admin, "sms_text_notifications_enabled", True, reason=WHY, password=PASSWORD)
    assert r.status_code == 200 and sms_mod.text_notifications_on() is True
    assert sms_mod.can_send_text() is True                                # the mock sender of the tests can send a text
    assert _put(client, admin, "sms_mode", "mock", reason=WHY, password=PASSWORD).status_code == 200
    assert sms_mod.can_send_text() is True


def test_the_background_jobs_follow_the_switch(client, admin, switches):
    assert _put(client, admin, "background_jobs_enabled", True).json()["value"] is True
    assert get_settings().background_jobs_enabled is True
    dash = client.get(f"{A}/dashboard", headers=admin).json()
    assert dash["background_jobs"]["enabled"] is True
    assert _put(client, admin, "background_jobs_enabled", False).json()["value"] is False
    assert client.get(f"{A}/dashboard", headers=admin).json()["background_jobs"]["enabled"] is False


# ---------------------------------------------------------------------------------------------- second batch: numbers, gateways
def test_a_number_switch_has_its_range_and_is_in_force_at_once(client, admin, switches):
    """The limits of signing in lived in the environment only. As a number switch: a whole number inside its range."""
    row = _row(client, admin, "max_failed_logins")
    # audit FU-02 (2026-11-30): it can loosen the lock against guessing passwords, so it asks for the password and a reason
    assert (row["kind"], row["min"], row["max"], row["unit"], row["group"], row["sensitive"]) == ("int", 3, 20, "times", "security", True)
    assert row["value"] == env_settings().max_failed_logins and row["overridden"] is False
    assert _err(_put(client, admin, "max_failed_logins", 3)) == "REASON_REQUIRED"
    asked = {"reason": WHY, "password": PASSWORD}
    for bad in (2, 21, True, "5", 4.5):
        r = _put(client, admin, "max_failed_logins", bad, **asked)
        assert r.status_code == 422 and _err(r) == "INVALID_SWITCH_VALUE", bad
    assert _put(client, admin, "max_failed_logins", 3, **asked).json()["value"] == 3
    assert get_settings().max_failed_logins == 3 and get_settings().lockout_minutes == env_settings().lockout_minutes

    email = make_account("STAFF")                               # the third wrong password locks, not the fifth
    for _ in range(3):
        assert client.post(f"{API}/auth/login", json={"email": email, "password": "Wrong-pass-1"}).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}).status_code == 423
    assert client.post(f"{A}/runtime-switches/max_failed_logins/reset", headers=admin, json=asked).json()["overridden"] is False


def test_every_switch_names_its_group_and_a_number_switch_overrides_a_number(client, admin, switches):
    rows = client.get(f"{A}/runtime-switches", headers=admin).json()
    assert {r["group"] for r in rows} == {"maintenance", "ops", "security", "otp", "sms", "carrier", "payment", "ai"}
    env = env_settings()
    for r in rows:
        spec = rs.SWITCHES[r["key"]]
        if r["kind"] == "int":
            assert spec.env and isinstance(getattr(env, r["key"]), (int, float)), r["key"]      # there is a setting behind it
            assert r["min"] < r["max"] and r["unit"] in ("seconds", "minutes", "days", "times"), r["key"]
        else:
            assert "min" not in r, r["key"]
    assert _err(_put(client, admin, "rate_limit_enabled", False)) == "REASON_REQUIRED"          # taking a protection away asks first


def test_a_gateway_taken_off_the_checkout_takes_no_new_payment_but_keeps_its_callbacks(client, admin, switches):
    from app.core.errors import AppError
    from app.integrations import payment_gateway as gw
    from app.models.ops import PaymentGateway
    from app.services import gateway_checkout
    assert gw.switched_on("VNPAY") and gw.switched_on(PaymentGateway.PAYOS)
    before = {g["gateway"]: g for g in gw.gateway_status()}
    assert _err(_put(client, admin, "gateway_vnpay_enabled", False)) == "REASON_REQUIRED"
    assert _put(client, admin, "gateway_vnpay_enabled", False, reason=WHY, password=PASSWORD).status_code == 200

    after = {g["gateway"]: g for g in gw.gateway_status()}
    assert after["VNPAY"]["enabled"] is False and set(after["VNPAY"]) == {"gateway", "mode", "enabled"}     # the list keeps its shape
    assert after["MOMO"] == before["MOMO"] and after["PAYOS"] == before["PAYOS"]
    with pytest.raises(AppError) as refused:
        gateway_checkout.begin(PaymentGateway.VNPAY)                           # a NEW payment
    assert refused.value.code == "GATEWAY_DISABLED" and refused.value.status == 503
    gw.real_adapter(PaymentGateway.VNPAY, strict=False)                        # what callbacks and status checks use: not refused
    shown = {i["name"]: i for i in client.get(f"{A}/integrations", headers=admin).json()}
    assert shown["VNPAY"]["enabled"] is False and shown["VNPAY"]["configured"] == before["VNPAY"]["enabled"]

    client.post(f"{A}/runtime-switches/gateway_vnpay_enabled/reset", headers=admin, json={"reason": WHY, "password": PASSWORD})
    assert {g["gateway"]: g for g in gw.gateway_status()} == before
