"""AI cost and limits (owner 2026-12-09): Gemini's thinking level, estimated cost with thinking tokens, the whole AI budget
with its 50 / 80 / 100 % marks, the daily cost cap over the four AI functions, a cut answer (MAX_TOKENS) and the Admin's
`GET /admin/ai-usage`.

No test calls a real model: providers and readers are scripted or go to httpx.MockTransport. The limits are patched in
memory (`usage._setting`), never written to `system_settings`; what was already spent today in the database (other tests,
or real calls when the database is the shared one) is subtracted, so every test starts from 0 USD.
"""
import json
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.core import runtime_switches as rs
from app.core.config import Settings, get_settings
from app.db.session import get_engine
from app.services.ai import htr, llm, photo_check, usage
from app.services.ai.llm import ProviderError, Reply
from tests.conftest import auth, login, make_account
from tests.test_ai_photo_check import Reader, _ot2
from tests.test_ai_photo_check import ai  # noqa: F401
from tests.test_api_orders import API, _sql
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import _err, cust, policy, staff, store, wcat  # noqa: F401
from tests.test_u5_studio import S, SPEC, Script, _capture, _text_draft, providers  # noqa: F401
from tests.test_v2_htr_hints import RT, _ot1, htr_env  # noqa: F401

HYDROGEN = "gemini-4-hydrogen"
TODAY = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()
BUDGET = 3.0007                 # an amount no real budget has: the audit rows of these tests are found (and removed) by it
ONE_CALL = Reply("Xong.", [], 1_000_000, 0)     # 1M input tokens of Hydrogen = 1.50 USD


def _gemini_json(text="xin chào", finish="STOP", usage_meta=None):
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": text}] if text else []}, "finishReason": finish}],
            "usageMetadata": usage_meta or {"promptTokenCount": 1000, "candidatesTokenCount": 200, "thoughtsTokenCount": 300}}


def _exec(sql: str, **p) -> None:
    from sqlalchemy import text
    with get_engine().begin() as c:
        c.execute(text(sql), p)


@pytest.fixture
def limits(monkeypatch):
    """The budget settings in memory, the spending counted from now, and the Admins to notify narrowed to a test Admin."""
    with get_engine().connect() as c:
        from sqlalchemy.orm import Session
        with Session(c) as s:
            base = usage.spent(s, date.fromisoformat(TODAY))
    real = usage.spent
    env = {"ai_budget_usd_total": BUDGET, "ai_budget_since": TODAY, "ai_daily_cost_cap_cents": 0}
    monkeypatch.setattr(usage, "spent", lambda session, since: tuple(round(x - b, 6) for x, b in zip(real(session, since), base)))
    monkeypatch.setattr(usage, "_setting", lambda session, key: env[key])
    email = make_account("ADMIN")
    env["admin_email"], env["admin_id"] = email, _sql("select id from accounts where email=:e", e=email)
    monkeypatch.setattr(usage, "_admin_ids", lambda session: [env["admin_id"]])
    wipe = "delete from audit_logs where action='AI_BUDGET_THRESHOLD' and new_value->>'budget_usd' = :b"
    _exec(wipe, b=repr(BUDGET))
    yield env
    _exec(wipe, b=repr(BUDGET))


def _marks() -> list[int]:
    from sqlalchemy import text
    with get_engine().connect() as c:
        return sorted(int(r[0]) for r in c.execute(text(
            "select new_value->>'threshold' from audit_logs where action='AI_BUDGET_THRESHOLD' and new_value->>'budget_usd' = :b"),
            {"b": repr(BUDGET)}))


def _say(client, cust, draft_id, text="chào"):
    return client.post(f"{S}/{draft_id}/messages", headers=cust, json={"text": text, "ai_consent": True})


# ---------------------------------------------------------------------------------------------------------- configuration
def test_hydrogen_is_the_default_model_and_gemini_goes_first():
    f = Settings.model_fields
    assert f["gemini_model"].default == HYDROGEN
    assert f["llm_provider_order"].default == f["htr_provider_order"].default == "gemini"      # Gemini only (owner 2026-12-09)
    assert (f["gemini_thinking_level_chat"].default, f["gemini_thinking_level_htr"].default) == ("low", "low")
    assert f["llm_timeout_seconds"].default == 60.0
    for name in ("gemini_thinking_level_chat", "gemini_thinking_level_htr", "llm_timeout_seconds"):
        assert name in rs.SWITCHES and rs.SWITCHES[name].group == "ai"         # the Admin changes them at run time
    assert rs.SWITCHES["gemini_thinking_level_chat"].check("xhigh") == "xhigh"
    with pytest.raises(ValueError):
        rs.SWITCHES["gemini_thinking_level_htr"].check("enormous")
    with pytest.raises(ValueError):
        Settings(database_url="postgresql://x", jwt_secret="x", gemini_thinking_level_chat="enormous")
    assert Settings(database_url="postgresql://x", jwt_secret="x", gemini_thinking_level_chat=" LOW ").gemini_thinking_level_chat == "low"


def test_the_thinking_switches_reach_the_configured_provider_and_reader(monkeypatch):
    s = get_settings()
    for name, value in (("gemini_api_key", "k"), ("gemini_model", HYDROGEN), ("gemini_thinking_level_chat", "medium"),
                        ("gemini_thinking_level_htr", "high"), ("llm_provider_order", "gemini"), ("htr_provider_order", "gemini")):
        monkeypatch.setattr(s, name, value)
    (p,), (r,) = llm.configured_providers(), htr.configured_readers()
    assert (p.name, p.model, p.thinking_level) == ("gemini", HYDROGEN, "medium")
    assert (r.name, r.model, r.thinking_level) == ("gemini", HYDROGEN, "high")


# ---------------------------------------------------------------------------------------------------------- thinkingConfig
@pytest.mark.parametrize("level,sent", [("low", {"thinkingLevel": "low"}), ("XHigh", {"thinkingLevel": "xhigh"}),
                                         ("", None), (None, None), ("default", None)])
def test_the_chat_provider_sends_thinking_config_only_when_a_level_is_set(level, sent):
    seen, tr = _capture(_gemini_json())
    rep = llm.GeminiProvider("k", HYDROGEN, thinking_level=level, transport=tr).complete("sys", [{"role": "user", "text": "hi"}], SPEC)
    cfg = seen["body"]["generationConfig"]
    assert cfg.get("thinkingConfig") == sent and ("thinkingConfig" in cfg) == (sent is not None)
    assert cfg["maxOutputTokens"] == llm.MAX_OUTPUT_TOKENS and seen["url"].endswith(f"/models/{HYDROGEN}:generateContent")
    assert (rep.input_tokens, rep.output_tokens) == (1000, 500)            # thinking tokens are output tokens


@pytest.mark.parametrize("level,sent", [("low", {"thinkingLevel": "low"}), ("", None)])
def test_the_photo_reader_sends_thinking_config_only_when_a_level_is_set(level, sent):
    seen, tr = _capture(_gemini_json("Net Viet"))
    t = htr.GeminiReader("k", HYDROGEN, thinking_level=level, transport=tr).read(b"\xff\xd8x")
    cfg = seen["body"]["generationConfig"]
    assert cfg.get("thinkingConfig") == sent and ("thinkingConfig" in cfg) == (sent is not None)
    assert cfg["maxOutputTokens"] == htr.MAX_OUTPUT_TOKENS >= 16000        # thinking counts inside it: 4096 cut answers
    assert (t.text, t.input_tokens, t.output_tokens) == ("Net Viet", 1000, 500)


# ---------------------------------------------------------------------------------------------------------- cost
def test_hydrogen_has_a_built_in_price_and_thinking_tokens_are_paid_as_output(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_prices", None)
    assert llm.prices()[HYDROGEN] == (1.5, 7.5)
    tin, tout = llm.gemini_usage(_gemini_json())                                   # 1000 in, 200 answer + 300 thinking
    assert (tin, tout) == (1000, 500)
    assert llm.cost_usd(HYDROGEN, tin, tout) == pytest.approx(1000 * 1.5 / 1e6 + 500 * 7.5 / 1e6) == 0.00525
    assert llm.cost_usd(HYDROGEN, 1000, 200) < llm.cost_usd(HYDROGEN, tin, tout)   # leaving thinking out would under-count
    assert llm.cost_usd("a-model-without-a-price", 1000, 1000) is None             # still never a guessed price
    monkeypatch.setattr(get_settings(), "llm_prices", json.dumps({HYDROGEN: [2, 10], "other": [1, 1]}))
    assert llm.prices()[HYDROGEN] == (2.0, 10.0) and llm.cost_usd("other", 1_000_000, 0) == 1.0     # LLM_PRICES on top
    monkeypatch.setattr(get_settings(), "llm_prices", "not json")
    assert llm.prices()[HYDROGEN] == (1.5, 7.5)                                    # a broken value keeps the built-in price


def test_a_chat_turn_stores_tokens_with_thinking_and_the_estimated_cost(client, cust, wcat, store, providers, limits):
    d = _text_draft(client, cust, wcat)
    providers["list"] = [llm.GeminiProvider("k", HYDROGEN, thinking_level="low",
                                            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=_gemini_json())))]
    r = _say(client, cust, d["id"])
    assert r.status_code == 200, r.text
    m = json.loads(_sql("select row_to_json(m)::text from ai_messages m where id=:i", i=r.json()["reply"]["id"]))
    assert (m["model"], m["model_calls"], m["input_tokens"], m["output_tokens"]) == (HYDROGEN, 1, 1000, 500)
    assert float(m["cost_usd"]) == 0.00525


def test_what_a_failed_provider_used_before_failing_is_counted(client, cust, wcat, store, providers, limits):
    d = _text_draft(client, cust, wcat)
    from tests.test_u5_studio import _call
    a = Script("a", [Reply("", _call("get_draft").tool_calls, 200_000, 0), ProviderError("SERVER", 500, "down")], model=HYDROGEN)
    b = Script("b", [Reply("từ b", [], 100_000, 0)], model=HYDROGEN)
    providers["list"] = [a, b]
    r = _say(client, cust, d["id"])
    assert r.status_code == 200 and r.json()["reply"]["provider"] == "b", r.text
    m = json.loads(_sql("select row_to_json(m)::text from ai_messages m where id=:i", i=r.json()["reply"]["id"]))
    assert m["attempts"][0]["input_tokens"] == 200_000 and m["attempts"][0]["cost_usd"] == 0.3
    assert (m["input_tokens"], m["model_calls"]) == (100_000, 3) and float(m["cost_usd"]) == pytest.approx(0.45)   # 0.15 + 0.30


# ---------------------------------------------------------------------------------------------------------- a cut answer
def test_an_answer_cut_at_the_token_limit_is_an_error_with_a_log_line_not_a_transcript(caplog):
    cut = _gemini_json("Kính gửi quý kh", "MAX_TOKENS", {"promptTokenCount": 1300, "candidatesTokenCount": 5, "thoughtsTokenCount": 16379})
    reader = htr.GeminiReader("k", HYDROGEN, thinking_level="low", transport=httpx.MockTransport(lambda q: httpx.Response(200, json=cut)))
    with caplog.at_level(logging.WARNING, logger="app.ai.htr"), pytest.raises(ProviderError) as e:
        reader.read(b"\xff\xd8x")
    assert e.value.reason == "TRUNCATED" and "MAX_TOKENS" in e.value.detail
    assert (e.value.input_tokens, e.value.output_tokens) == (1300, 16384)
    assert any("output limit" in rec.getMessage() and HYDROGEN in rec.getMessage() for rec in caplog.records)
    # nobody else to ask: nothing read (never the cut text), and the call is still counted with its cost
    reading = htr.read_page(b"\xff\xd8x", [reader])
    assert reading.transcript is None
    (a,) = reading.attempts
    assert (a["ok"], a["reason"], a["feature"], a["input_tokens"], a["output_tokens"]) == (False, "TRUNCATED", "htr_hints", 1300, 16384)
    assert a["cost_usd"] == pytest.approx(1300 * 1.5 / 1e6 + 16384 * 7.5 / 1e6)
    assert htr.usage_of(reading.attempts) == {"calls": 1, "input_tokens": 1300, "output_tokens": 16384, "cost_usd": a["cost_usd"]}
    # the photo check on the same reader claims nothing either
    assert photo_check.check(b"\xff\xd8x", [reader], photo_check.QC_PROMPT, feature="qc_check").status == "NOT_READ"


def test_a_cut_page_is_stored_as_failed_with_what_it_cost(client, cust, wcat, store, htr_env, limits):
    cut = _gemini_json("Net Vi", "MAX_TOKENS", {"promptTokenCount": 2000, "candidatesTokenCount": 4, "thoughtsTokenCount": 996})
    htr_env["readers"] = [htr.GeminiReader("k", HYDROGEN, transport=httpx.MockTransport(lambda q: httpx.Response(200, json=cut)))]
    oid, _ = _ot1(client, cust, wcat, store)
    r = client.post(f"{API}/orders/{oid}{RT}", headers=cust, json={"consent": True})
    assert r.status_code == 200 and r.json()["read_now"][0]["status"] == "FAILED", r.text
    row = _sql("select json_build_object('s', status, 't', transcript, 'a', attempts) from htr_readings where order_id=:o", o=oid)
    assert row["s"] == "FAILED" and row["t"] is None and row["a"][0]["reason"] == "TRUNCATED"
    assert row["a"][0]["cost_usd"] == pytest.approx(2000 * 1.5 / 1e6 + 1000 * 7.5 / 1e6)
    w = client.get(f"{API}/orders/{oid}/sketch", headers=cust).json()
    assert w["text_hints"]["state"] == "FAILED" and w["text_hints"]["words"] == {}


# ---------------------------------------------------------------------------------------------------------- the budget
def test_the_budget_is_marked_at_50_80_100_percent_and_then_every_ai_call_is_refused(client, cust, wcat, store, providers,
                                                                                   htr_env, limits):
    d = _text_draft(client, cust, wcat)
    providers["list"] = [Script("gemini", [ONE_CALL, ONE_CALL, ONE_CALL, ONE_CALL], model=HYDROGEN)]
    assert client.get(f"{S}/assistant/status", headers=cust).json()["available"] is True
    assert _say(client, cust, d["id"]).status_code == 200                      # 1.50 of 3.0007 USD
    assert _marks() == []
    assert _say(client, cust, d["id"], "nữa").status_code == 200               # 3.00 USD: 99.98 %
    assert _marks() == [50, 80]
    notes = _sql("select count(*) from notifications where account_id=:a and title like '%80%%'", a=limits["admin_id"])
    assert notes == 1                                                          # one message, for the highest mark passed
    assert client.get(f"{S}/assistant/status", headers=cust).json()["available"] is True
    assert _say(client, cust, d["id"], "nữa nữa").status_code == 200           # 4.50 USD: over the budget, this call still ends
    assert _marks() == [50, 80, 100]
    body = _sql("select body from notifications where account_id=:a and title like 'Ngân sách AI đã hết%' ", a=limits["admin_id"])
    assert "đang bị chặn" in body and "ước tính" in body
    # from here on: refused before any provider is called, everywhere
    r = _say(client, cust, d["id"], "thêm")
    assert r.status_code == 503 and _err(r) == "AI_BUDGET_EXHAUSTED" and r.json()["error"]["details"] == {"scope": "TOTAL"}
    assert len(providers["list"][0].seen) == 3
    assert client.get(f"{S}/assistant/status", headers=cust).json()["available"] is False
    oid, _ = _ot1(client, cust, wcat, store)
    r = client.post(f"{API}/orders/{oid}{RT}", headers=cust, json={"consent": True})
    assert r.status_code == 503 and _err(r) == "AI_BUDGET_EXHAUSTED" and htr_env["readers"][0].calls == 0
    assert client.get(f"{API}/orders/{oid}{RT}", headers=cust).json()["available"] is False
    # the forms keep working: the draft is still edited and checked without the AI
    assert client.patch(f"{S}/{d['id']}", headers=cust, json={"text": "Tự sửa"}).status_code == 200
    assert client.post(f"{S}/{d['id']}/check", headers=cust).status_code == 200
    # marks are written once: nothing new while it stays exhausted
    assert _marks() == [50, 80, 100]
    # the Admin raises the budget: the AI answers again, and the marks of the new budget start over
    limits["ai_budget_usd_total"] = 0                                          # 0 = no budget
    assert _say(client, cust, d["id"], "thêm").status_code == 200


def test_the_daily_cost_cap_covers_the_photo_functions_too(client, cust, staff, mgr, wcat, robot, tech, store, providers, ai,
                                                           limits):
    from tests.test_api_photos_acceptance import T, _add, _written
    limits["ai_budget_usd_total"], limits["ai_daily_cost_cap_cents"] = 0, 100                 # 1 USD a day, no whole budget
    # a QC check on a priced model: 100 000 input tokens = 0.15 USD, kept with the evaluation
    oid, jid = _written(client, cust, staff, mgr, wcat, robot, tech)
    ph, _ = _add(client, tech, store, jid, "OVERALL")

    class Priced(Reader):
        def read(self, jpeg, prompt=htr.PROMPT):
            t = super().read(jpeg, prompt)
            return htr.Transcript(t.provider, HYDROGEN, t.text, t.finish, 100_000, 0)
    ai["readers"] = [Priced({"issues": [], "view": "OVERALL", "transcript": "Kính gửi quý khách"})]
    ai["readers"][0].model = HYDROGEN
    r = client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=tech[0], json={})
    assert r.status_code == 201, r.text
    assert r.json()["metrics"]["usage"] == {"calls": 1, "input_tokens": 100_000, "output_tokens": 0, "cost_usd": 0.15}
    # a customer's photo check: 0.15 USD more, kept with the reading (`feature` tells it from the OT-1 hints)
    _, photo = _ot2(client, cust, store, wcat)
    att = _sql("select attempts from htr_readings where input_id=:i", i=photo["id"])
    assert att[0]["feature"] == "photo_check" and att[0]["cost_usd"] == 0.15
    # the chat takes today past the cap ...
    d = _text_draft(client, cust, wcat)
    providers["list"] = [Script("gemini", [ONE_CALL], model=HYDROGEN)]
    assert _say(client, cust, d["id"]).status_code == 200
    r = _say(client, cust, d["id"], "nữa")
    assert r.status_code == 503 and _err(r) == "AI_BUDGET_EXHAUSTED" and r.json()["error"]["details"] == {"scope": "DAILY"}
    # ... and the photo functions stop with it: QC refused, the customer's upload goes through without the AI
    r = client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=tech[0], json={})
    assert r.status_code == 503 and _err(r) == "AI_BUDGET_EXHAUSTED"
    assert client.get(f"{T}/ai-check/status", headers=tech[0]).json()["available"] is False
    seen = len(ai["readers"][0].prompts)
    _, photo = _ot2(client, cust, store, wcat)
    assert photo["quality_result"]["ai"]["status"] == "SKIPPED" and len(ai["readers"][0].prompts) == seen
    assert client.get(f"{API}/orders/ai-photo-check/info", headers=cust).json()["available"] is False
    assert _marks() == []                                                      # no whole budget: no marks


# ---------------------------------------------------------------------------------------------------------- GET /admin/ai-usage
def test_ai_usage_is_for_the_admin_only(client):
    url = f"{API}/admin/ai-usage"
    assert client.get(url).status_code == 401
    for role in ("CUSTOMER", "STAFF", "TECHNICAL_STAFF", "MANAGER"):
        r = client.get(url, headers=auth(client, role))
        assert r.status_code == 403 and _err(r) == "FORBIDDEN", role
    assert client.get(url, headers=auth(client, "ADMIN")).status_code == 200


def test_ai_usage_reports_calls_tokens_and_cost_by_day_and_function(client, cust, wcat, store, providers, htr_env, limits):
    admin = {"Authorization": f"Bearer {login(client, limits['admin_email'])['access_token']}"}
    url = f"{API}/admin/ai-usage"
    before = {(x["date"], x["feature"]): x for x in client.get(url, headers=admin, params={"from": TODAY, "to": TODAY}).json()["days"]}
    d = _text_draft(client, cust, wcat)
    providers["list"] = [llm.GeminiProvider("k", HYDROGEN, thinking_level="low",
                                            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=_gemini_json())))]
    assert _say(client, cust, d["id"]).status_code == 200                      # 1000 in, 500 out, 0.00525 USD
    page = _gemini_json("Net Viet Nam\nxuong viet tay", "STOP", {"promptTokenCount": 2000, "candidatesTokenCount": 30, "thoughtsTokenCount": 70})
    htr_env["readers"] = [htr.GeminiReader("k", HYDROGEN, transport=httpx.MockTransport(lambda q: httpx.Response(200, json=page)))]
    oid, _ = _ot1(client, cust, wcat, store)
    assert client.post(f"{API}/orders/{oid}{RT}", headers=cust, json={"consent": True}).json()["read_now"][0]["status"] == "READ"
    out = client.get(url, headers=admin, params={"from": TODAY, "to": TODAY}).json()
    assert out["estimate"] is True and "ƯỚC TÍNH" in out["note"] and out["timezone"] == "Asia/Ho_Chi_Minh"
    assert out["prices_usd_per_1m_tokens"][HYDROGEN] == {"input": 1.5, "output": 7.5}
    now = {(x["date"], x["feature"]): x for x in out["days"]}

    def grew(feature, key):
        return now[(TODAY, feature)][key] - before.get((TODAY, feature), {}).get(key, 0)
    assert (grew("chat", "calls"), grew("chat", "input_tokens"), grew("chat", "output_tokens")) == (1, 1000, 500)
    assert grew("chat", "cost_usd") == pytest.approx(0.00525)
    assert (grew("htr_hints", "calls"), grew("htr_hints", "input_tokens"), grew("htr_hints", "output_tokens")) == (1, 2000, 100)
    assert grew("htr_hints", "cost_usd") == pytest.approx(2000 * 1.5 / 1e6 + 100 * 7.5 / 1e6)
    assert set(out["totals"]["by_feature"]) == set(usage.FEATURES)
    assert out["totals"]["calls"] == sum(x["calls"] for x in out["days"])
    assert out["totals"]["cost_usd"] == pytest.approx(sum(x["cost_usd"] for x in out["days"]))
    b = out["budget"]
    assert b["budget_usd"] == BUDGET and b["since"] == TODAY and b["exhausted"] is False and b["daily_cap_usd"] is None
    assert b["spent_usd"] == pytest.approx(0.00525 + 0.00375) and b["remaining_usd"] == pytest.approx(BUDGET - 0.009)
    assert b["percent"] == 0.3 and b["thresholds_notified"] == [] and "blocked" not in b
    # the range: both ends included, checked, bounded
    tomorrow = (date.fromisoformat(TODAY) + timedelta(days=1)).isoformat()
    assert client.get(url, headers=admin, params={"from": tomorrow, "to": tomorrow}).json()["days"] == []
    r = client.get(url, headers=admin, params={"from": tomorrow, "to": TODAY})
    assert r.status_code == 422 and _err(r) == "INVALID_RANGE"
    r = client.get(url, headers=admin, params={"from": "2020-01-01", "to": TODAY})
    assert r.status_code == 422 and _err(r) == "RANGE_TOO_LONG"
    assert client.get(url, headers=admin, params={"from": "hôm qua"}).status_code == 422
    assert client.get(url, headers=admin).json()["from"] == TODAY              # default: from the day the budget counts from


@pytest.mark.real_ai_limits
def test_the_budget_settings_are_admin_parameters_with_the_owner_defaults():
    from app.services import htr_hints, photo_ai, quality_ai
    from app.services.admin_system import SPECS, SettingError
    from app.services.ai import assistant
    assert (assistant.SETTINGS_DEFAULTS["ai_daily_model_calls"], assistant.SETTINGS_DEFAULTS["ai_daily_messages_per_customer"]) == (300, 20)
    assert htr_hints.SETTINGS_DEFAULTS["htr_daily_pages"] == photo_ai.DEFAULTS["htr_daily_pages"] == quality_ai.DEFAULTS["htr_daily_pages"] == 50
    assert SPECS["ai_budget_usd_total"].default == usage.DEFAULTS["ai_budget_usd_total"] == 30
    assert SPECS["ai_daily_cost_cap_cents"].default == usage.DEFAULTS["ai_daily_cost_cap_cents"] == 150
    assert SPECS["ai_budget_since"].default == usage.DEFAULTS["ai_budget_since"]
    assert (SPECS["ai_daily_model_calls"].default, SPECS["ai_daily_messages_per_customer"].default,
            SPECS["htr_daily_pages"].default) == (300, 20, 50)
    assert SPECS["ai_budget_since"].check(" 2027-01-05 ") == "2027-01-05"
    for bad in ("05/01/2027", "2027-13-01", 20270105, None):
        with pytest.raises(SettingError):
            SPECS["ai_budget_since"].check(bad)
