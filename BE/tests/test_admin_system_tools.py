"""Maintenance mode, announcements and the AI provider switches (owner request 2026-11-30, third batch).

Switch overrides are kept in memory (see tests/test_runtime_switches.py), and an announcement is narrowed to the accounts of
the test: the test database may be the shared one, and a test must never lock real people out or write to them.
"""
import pytest
from sqlalchemy import select

from app.core import runtime_switches as rs
from app.core.config import env_settings, get_settings
from app.models.account import Account
from app.services.admin_system import AdminSystemService
from tests.conftest import PASSWORD, login, make_account
from tests.test_api_orders import API, _sql

A = f"{API}/admin"
WHY = "Nâng cấp cơ sở dữ liệu tối nay"


@pytest.fixture
def switches():
    mem = rs.MemoryStore()
    old = rs.use_store(mem)
    yield mem
    rs.use_store(old)


def _bearer(client, email):
    return {"Authorization": f"Bearer {login(client, email)['access_token']}"}


@pytest.fixture
def admin(client):
    return _bearer(client, make_account("ADMIN"))


def _err(r):
    return r.json()["error"]["code"]


def _put(client, admin, key, value, **kw):
    return client.put(f"{A}/runtime-switches/{key}", headers=admin, json={"value": value, **kw})


# ---------------------------------------------------------------------------------------------- maintenance
def test_maintenance_keeps_out_who_the_admin_chose_and_never_the_admin(client, admin, switches):
    customer, staff = make_account("CUSTOMER"), make_account("STAFF")
    c, s = _bearer(client, customer), _bearer(client, staff)
    assert _err(_put(client, admin, "maintenance_mode", "customers")) == "REASON_REQUIRED"        # it takes the service away: asks first
    assert _put(client, admin, "maintenance_mode", "customers", reason=WHY, password=PASSWORD).status_code == 200

    r = client.get(f"{API}/me", headers=c)
    assert r.status_code == 503 and _err(r) == "MAINTENANCE" and r.json()["error"]["details"] == {"scope": "customers", "note": None}
    assert "bảo trì" in r.json()["error"]["message"]                             # the default sentence
    assert client.get(f"{API}/orders", headers=c).status_code == 503
    assert client.get(f"{API}/me", headers=s).status_code == 200                 # the workshop keeps working
    assert client.get(f"{API}/me", headers=admin).status_code == 200
    assert client.get(f"{API}/health").status_code == 200                        # no sign-in: never kept out
    assert login(client, customer)["access_token"]                               # signing in still answers (the next call says why)
    assert client.post(f"{API}/auth/logout", headers=c).status_code in (200, 204)   # and signing out works

    assert _put(client, admin, "maintenance_message", "  Bảo trì đến   22 giờ.  ").json()["value"] == "Bảo trì đến 22 giờ."
    c = _bearer(client, customer)
    assert client.get(f"{API}/me", headers=c).json()["error"]["message"] == "Bảo trì đến 22 giờ."
    shown = client.get(f"{A}/dashboard", headers=admin).json()["maintenance"]
    assert shown == {"mode": "customers", "message": "Bảo trì đến 22 giờ."}

    assert _put(client, admin, "maintenance_mode", "all", reason=WHY, password=PASSWORD).status_code == 200
    blocked = client.get(f"{API}/me", headers=s)
    assert blocked.status_code == 503 and blocked.json()["error"]["details"] == {"scope": "all", "note": "Bảo trì đến 22 giờ."}
    assert client.get(f"{A}/accounts", headers=admin).status_code == 200         # the Admin is never kept out

    assert _put(client, admin, "maintenance_mode", "off", reason=WHY, password=PASSWORD).status_code == 200
    assert client.get(f"{API}/me", headers=c).status_code == 200 and client.get(f"{API}/me", headers=s).status_code == 200
    assert _err(_put(client, admin, "maintenance_mode", "everyone", reason=WHY, password=PASSWORD)) == "INVALID_SWITCH_VALUE"
    assert _err(_put(client, admin, "maintenance_message", "   ")) == "INVALID_SWITCH_VALUE"
    assert _err(_put(client, admin, "maintenance_message", "x" * 301)) == "INVALID_SWITCH_VALUE"


def test_a_robot_agent_key_does_not_pass_through_the_maintenance_gate():
    """A robot in the middle of a page must be able to report whatever the switch says: its key is resolved before the gate."""
    import inspect

    from app.api import deps
    body = inspect.getsource(deps.current_principal)
    assert body.index("_agent_principal(session, token, request)") < body.index("_maintenance_gate(request, acc)")
    assert "_maintenance_gate" not in inspect.getsource(deps._agent_principal)


# ---------------------------------------------------------------------------------------------- announcements
@pytest.fixture
def own_accounts(monkeypatch):
    """Announcements of this test reach accounts made by tests only."""
    real = AdminSystemService._audience

    def narrowed(self, roles):
        mine = set(self.session.scalars(select(Account.id).where(Account.email.like("pytest\\_%"))))
        return [i for i in real(self, roles) if i in mine]
    monkeypatch.setattr(AdminSystemService, "_audience", narrowed)


def test_an_announcement_reaches_the_chosen_roles_in_the_app_and_by_mail_when_asked(client, admin, own_accounts, mailbox):
    staff, customer, locked = make_account("STAFF"), make_account("CUSTOMER"), make_account("STAFF")
    assert client.patch(f"{A}/accounts/{_sql('select id from accounts where email=:e', e=locked)}", headers=admin,
                        json={"status": "LOCKED"}).status_code == 200
    body = {"title": "  Xưởng nghỉ   lễ ", "body": "Xưởng nghỉ từ 30/4 đến 1/5.", "roles": ["STAFF", "MANAGER"]}
    assert _err(client.post(f"{A}/announcements", headers=admin, json={**body, "password": "not-mine"})) == "PASSWORD_INCORRECT"
    assert client.post(f"{A}/announcements", headers=admin, json=body).status_code == 422                # no password at all
    assert client.post(f"{A}/announcements", headers=admin, json={**body, "roles": [], "password": PASSWORD}).status_code == 422
    assert client.post(f"{A}/announcements", headers=admin, json={**body, "roles": ["ROBOT"], "password": PASSWORD}).status_code == 422
    assert _sql("select count(*) from notifications where msg_code='ANNOUNCE' and account_id=(select id from accounts where email=:e)", e=staff) == 0

    r = client.post(f"{A}/announcements", headers=admin, json={**body, "password": PASSWORD})
    assert r.status_code == 201 and r.json()["email"] is False and r.json()["recipients"] >= 1

    def got(email, channel="IN_APP"):
        return _sql("""select title || '|' || body from notifications where msg_code='ANNOUNCE' and channel=cast(:c as notification_channel)
                       and account_id=(select id from accounts where email=:e) order by id desc limit 1""", e=email, c=channel)
    assert got(staff) == "Xưởng nghỉ lễ|Xưởng nghỉ từ 30/4 đến 1/5."                # the Admin's own words, tidied
    assert got(customer) is None and got(locked) is None and got(staff, "EMAIL") is None
    bell = client.get(f"{API}/me/notifications", headers=_bearer(client, staff)).json()["items"][0]
    assert bell["title"] == "Xưởng nghỉ lễ" and bell["type"] == "SYSTEM"

    from app.core.ratelimit import limiter
    if get_settings().rate_limit_enabled:                                        # five tries in ten minutes, refused ones included
        sixth = client.post(f"{A}/announcements", headers=admin, json={**body, "password": PASSWORD})
        assert sixth.status_code == 429 and _err(sixth) == "RATE_LIMITED"
    limiter.reset()
    r = client.post(f"{A}/announcements", headers=admin, json={"title": "Bảo trì tối nay", "body": "Hệ thống tạm ngưng từ 22 giờ.",
                                                               "roles": ["CUSTOMER"], "email": True, "password": PASSWORD})
    assert r.status_code == 201 and r.json()["email"] is True
    assert got(customer, "EMAIL") == "Bảo trì tối nay|Hệ thống tạm ngưng từ 22 giờ."
    assert any(m[0] == customer and "Bảo trì tối nay" in m[1] and "tạm ngưng từ 22 giờ" in m[2] for m in mailbox)
    assert not any(m[0] == staff and "Bảo trì tối nay" in m[1] for m in mailbox)

    seen = client.get(f"{A}/announcements", headers=admin).json()
    assert seen["sent"][0]["title"] == "Bảo trì tối nay" and seen["sent"][0]["roles"] == ["CUSTOMER"] and seen["sent"][0]["email"] is True
    assert seen["sent"][1]["title"] == "Xưởng nghỉ lễ" and seen["sent"][1]["recipients"] >= 1 and seen["sent"][0]["by_name"]
    assert set(seen["audience"]) == {"CUSTOMER", "STAFF", "TECHNICAL_STAFF", "MANAGER", "ADMIN"} and seen["audience"]["ADMIN"] >= 1
    assert client.get(f"{A}/announcements", headers=_bearer(client, staff)).status_code == 403


# ---------------------------------------------------------------------------------------------- AI providers and models
def test_the_admin_chooses_the_ai_provider_order_and_the_models_among_what_the_server_has_keys_for(client, admin, switches, monkeypatch):
    from app.services.ai import llm
    env = env_settings()
    monkeypatch.setattr(env, "anthropic_api_key", "test-key-a")
    monkeypatch.setattr(env, "gemini_api_key", "test-key-g")
    monkeypatch.setattr(env, "openai_api_key", None)
    monkeypatch.setattr(env, "gemini_model", None)
    monkeypatch.setattr(env, "llm_provider_order", "anthropic,openai,gemini")
    ok = {"reason": "Đổi sang mô hình rẻ hơn", "password": PASSWORD}

    row = next(s for s in client.get(f"{A}/runtime-switches", headers=admin).json() if s["key"] == "llm_provider_order")
    assert (row["kind"], row["group"], row["sensitive"], row["max_length"]) == ("text", "ai", True, 60)
    assert "anthropic, gemini" in row["note"] and "openai" in row["note"].split("Chưa có khoá")[1] and "test-key" not in str(row)

    for bad in ("claude", "anthropic,anthropic", "", "anthropic;gemini", 5):
        assert _err(_put(client, admin, "llm_provider_order", bad, **ok)) == "INVALID_SWITCH_VALUE", bad
    assert _err(_put(client, admin, "llm_provider_order", "gemini,anthropic")) == "REASON_REQUIRED"   # a paid API: asks first
    none_keyed = _put(client, admin, "llm_provider_order", "openai", **ok)
    assert none_keyed.status_code == 409 and _err(none_keyed) == "SWITCH_NOT_AVAILABLE"            # the assistant would stop

    assert _put(client, admin, "llm_provider_order", " Gemini , anthropic ", **ok).json()["value"] == "gemini,anthropic"
    assert _put(client, admin, "gemini_model", "gemini-test-1", **ok).status_code == 200
    assert _err(_put(client, admin, "anthropic_model", "bad name!", **ok)) == "INVALID_SWITCH_VALUE"
    assert get_settings().llm_provider_order == "gemini,anthropic" and get_settings().gemini_model == "gemini-test-1"
    infos = llm.provider_infos()                                                 # what the assistant itself reads
    assert [(i.name, i.model, i.configured) for i in infos] == [("gemini", "gemini-test-1", True), ("anthropic", env.anthropic_model, True)]

    model_row = next(s for s in client.get(f"{A}/runtime-switches", headers=admin).json() if s["key"] == "openai_model")
    assert "chưa có khoá" in model_row["note"].lower()
    back = client.post(f"{A}/runtime-switches/llm_provider_order/reset", headers=admin, json=ok)
    assert back.json()["overridden"] is False and get_settings().llm_provider_order == "anthropic,openai,gemini"
