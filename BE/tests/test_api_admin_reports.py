"""Phase 5b: Admin system parameters / integrations / dashboard (UC-49, 50, 52) and the Manager dashboard / reports (UC-45, 46,
FR-50). Real database.

The shared database holds the real settings: a test never changes a value, it only writes the value already in force (a no-op
for the business) to exercise the write path and the audit; every refused value is checked to have changed nothing.
Report figures include real data, so they are checked as differences before / after the test's own payment.
"""
import io
import json
import re
from datetime import date, datetime, timedelta

import pytest
from openpyxl import load_workbook

from app.services.reports import VN
from tests.test_api_orders import API, _sql
from tests.test_api_payments import _paid
from tests.test_api_workshop import _err, _user, cust, policy, staff, store, wcat  # noqa: F401

A, M = f"{API}/admin", f"{API}/manager"


def _today():
    """The workshop's day (Asia/Ho_Chi_Minh), which the reports count by: the machine's own day is the day before from
    00:00 to 07:00 there (CI runs in UTC; 2026-12-10 the payment of "today" was not in the report)."""
    return datetime.now(VN).date()


def _settings(client, h):
    r = client.get(f"{A}/settings", headers=h)
    assert r.status_code == 200, r.text
    return {s["key"]: s for s in r.json()}


def test_admin_reads_and_writes_system_parameters(client):
    admin, admin_id = _user(client, "ADMIN")
    s = _settings(client, admin)
    assert {"quotation_valid_days", "deposit_deadline_days", "auto_accept_days", "photo_purge_enabled",
            "order_types_enabled", "fallback_shipping_fees"} <= set(s)
    before = _sql("select value::text from system_settings where key='max_pages_per_order'")
    bad = [("max_pages_per_order", 0), ("max_pages_per_order", "5"), ("max_pages_per_order", True),
           ("max_upload_mb", 50), ("photo_purge_enabled", "yes"), ("order_types_enabled", ["OT9_UNKNOWN"]),
           ("fallback_shipping_fees", {"FLAT_BOX_A4": 1}), ("accept_reminder_days", s["auto_accept_days"]["value"])]
    for key, value in bad:
        r = client.put(f"{A}/settings/{key}", headers=admin, json={"value": value})
        assert r.status_code == 422 and _err(r) == "INVALID_SETTING", (key, value, r.text)
    assert client.put(f"{A}/settings/jwt_secret", headers=admin, json={"value": 1}).status_code == 404
    assert _sql("select value::text from system_settings where key='max_pages_per_order'") == before    # nothing written

    current = s["max_pages_per_order"]["value"]                                     # no-op write of the value in force
    r = client.put(f"{A}/settings/max_pages_per_order", headers=admin, json={"value": current, "reason": "pytest"})
    assert r.status_code == 200 and r.json()["value"] == current and r.json()["updated_by"] == admin_id
    assert _sql("""select count(*) from audit_logs where actor_id=:a and action='SETTING_UPDATE'
                   and new_value->>'key' = 'max_pages_per_order'""", a=admin_id) == 1
    for role in ("MANAGER", "STAFF"):
        assert client.get(f"{A}/settings", headers=_user(client, role)[0]).status_code == 403


def test_every_setting_says_what_it_is_so_the_admin_screen_can_edit_it(client):
    """2026-11-30: the web page only had editors for the settings it knew by name; the others (the pickup follow-up days, the
    AI limits) showed as read-only JSON. The list now carries the kind, range and choices, taken from the very check that
    guards the write, so the two cannot drift apart."""
    from app.services.admin_system import SPECS
    admin, _ = _user(client, "ADMIN")
    s = _settings(client, admin)
    assert set(s) == set(SPECS) and not any(k.startswith("runtime.") for k in s)
    # "date" since 2026-12-09: ai_budget_since, a day as YYYY-MM-DD
    assert {v["type"] for v in s.values()} == {"int", "bool", "choice", "order_types", "fees", "date"}
    assert s["ai_budget_since"]["type"] == "date" and SPECS["ai_budget_since"].check(s["ai_budget_since"]["value"])
    for key, item in s.items():
        check = SPECS[key].check
        if item["type"] == "int":
            assert check(item["min"]) == item["min"] and check(item["max"]) == item["max"], key
            for outside in (item["min"] - 1, item["max"] + 1):
                with pytest.raises(ValueError):
                    check(outside)
        elif item["type"] == "choice":
            assert item["options"] and all(check(o) == o for o in item["options"]), key
            with pytest.raises(ValueError):
                check("not-an-option")
    assert (s["pickup_cancel_unreachable_days"]["min"], s["pickup_cancel_unreachable_days"]["max"]) == (1, 180)
    assert s["ot1_recovery_engine"]["options"] == ["v1", "v2"]


def test_integrations_show_status_without_secrets(client):
    admin, admin_id = _user(client, "ADMIN")
    r = client.get(f"{A}/integrations", headers=admin)
    assert r.status_code == 200
    names = {i["name"]: i for i in r.json()}
    assert {"VNPAY", "MOMO", "PAYOS", "GHN", "SMTP", "STORAGE", "GOOGLE_LOGIN"} <= set(names)
    assert names["GHN"]["toggleable"] is True and names["VNPAY"]["toggleable"] is False
    blob = json.dumps(r.json()).lower()
    assert all(w not in blob for w in ("token", "secret", "password", "key\""))
    r = client.put(f"{A}/integrations/VNPAY", headers=admin, json={"enabled": True})
    assert r.status_code == 422 and _err(r) == "INTEGRATION_NOT_TOGGLEABLE"
    ghn = names["GHN"]["enabled"]                                                   # no-op: the flag stays as it is
    r = client.put(f"{A}/integrations/ghn", headers=admin, json={"enabled": ghn, "reason": "pytest"})
    assert r.status_code == 200 and r.json()["enabled"] is ghn
    assert _sql("select count(*) from audit_logs where actor_id=:a and action='INTEGRATION_TOGGLE'", a=admin_id) == 1


def test_admin_system_dashboard(client):
    admin, _ = _user(client, "ADMIN")
    d = client.get(f"{A}/dashboard", headers=admin).json()
    assert d["database_ms"] >= 0 and d["accounts"]["by_role"]["ADMIN"]["ACTIVE"] >= 1
    assert d["accounts"]["active_sessions"] >= 1 and d["accounts"]["new_last_7_days"] >= 1
    assert {"total", "online", "by_status"} <= set(d["robots"]) and isinstance(d["integrations"], list)
    assert d["background_jobs"]["enabled"] is False and "emails_failed_last_24h" in d["notifications"]


def test_manager_dashboard_shows_late_orders(client, cust, staff, wcat):
    mgr, _ = _user(client, "MANAGER")
    oid, q, p = _paid(client, cust, staff[0], wcat)
    yesterday = _today() - timedelta(days=1)
    _sql("""update orders set eta = cast(:d as date) where id=:o
            and set_config('app.status_reason', 'pytest', true) is not null returning 1""", o=oid, d=yesterday.isoformat())
    d = client.get(f"{M}/dashboard", headers=mgr)
    assert d.status_code == 200, d.text
    d = d.json()
    late = {x["order_id"]: x for x in d["late_orders"]}
    assert oid in late and late[oid]["days_late"] >= 1
    assert d["orders_by_status"].get("CONFIRMED", 0) >= 1 and d["pending"]["orders_to_schedule"] >= 1
    assert {"jobs_today", "jobs_next_7_days", "low_stock", "due_in_2_days"} <= set(d)
    assert client.get(f"{M}/dashboard", headers=staff[0]).status_code == 403


def test_reports_count_the_cash_received(client, cust, staff, wcat):
    mgr, _ = _user(client, "MANAGER")
    today = _today().isoformat()

    def received():
        r = client.get(f"{M}/reports", headers=mgr, params={"from": today, "to": today, "group": "day"})
        assert r.status_code == 200, r.text
        return r.json()
    before = received()
    oid, q, p = _paid(client, cust, staff[0], wcat)
    after = received()
    paid = int(_sql("select amount from payments where id=:p", p=p["id"]))
    # audit FU-03: the test gateway's money is not revenue, it is counted apart
    assert after["revenue"]["received"] == before["revenue"]["received"]
    excluded = after["revenue"]["test_payments_excluded"]["received"] - before["revenue"]["test_payments_excluded"]["received"]
    assert excluded == paid
    _sql("update payments set gateway_payload = jsonb_set(gateway_payload, '{mode}', '\"LIVE\"') where id=:p returning id", p=p["id"])
    after = received()                                             # the same payment, had it been real money
    assert after["revenue"]["received"] - before["revenue"]["received"] == paid
    assert after["revenue"]["net"] == after["revenue"]["received"] - after["revenue"]["refunded"]
    assert after["rates"]["submitted"] >= before["rates"]["submitted"] + 1
    assert {"output_by_type", "robots", "late_completed"} <= set(after)
    for params, code in (({"from": today, "to": "2020-01-01"}, "INVALID_PERIOD"),
                         ({"from": "2024-01-01", "to": today}, "PERIOD_TOO_LONG")):
        r = client.get(f"{M}/reports", headers=mgr, params=params)
        assert r.status_code == 422 and _err(r) == code
    assert client.get(f"{M}/reports", headers=mgr, params={"group": "year"}).status_code == 422


def test_reports_export_to_excel(client):
    mgr, _ = _user(client, "MANAGER")
    r = client.get(f"{M}/reports/export", headers=mgr, params={"group": "month"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="bao-cao_' in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Tổng quan", "Doanh thu", "Sản lượng", "Robot", "Trễ ETA"]
    ov = wb["Tổng quan"]
    labels = {ov.cell(row=r, column=1).value: ov.cell(row=r, column=2).value for r in range(1, ov.max_row + 1)}
    rep = client.get(f"{M}/reports", headers=mgr, params={"group": "month"}).json()
    assert labels["Tiền đã nhận"] == rep["revenue"]["received"] and labels["Doanh thu thuần"] == rep["revenue"]["net"]
    assert labels["Người xuất"] and labels["Đơn đã gửi"] == rep["rates"]["submitted"]


def test_reports_export_to_pdf(client):
    mgr, _ = _user(client, "MANAGER")
    r = client.get(f"{M}/reports/export", headers=mgr, params={"group": "month", "format": "pdf"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert 'filename="bao-cao_' in r.headers["content-disposition"] and r.headers["content-disposition"].endswith('.pdf"')
    assert r.content[:5] == b"%PDF-"
    assert client.get(f"{M}/reports/export", headers=mgr, params={"format": "docx"}).status_code == 422
    r = client.get(f"{M}/reports/export", headers=mgr, params={"from": "2024-01-01", "format": "pdf"})
    assert r.status_code == 422 and _err(r) == "PERIOD_TOO_LONG"


def test_report_pdf_long_tables_go_over_several_pages():
    """Unit test (no DB): 120 late orders do not fit on one page; the table carries on and every page is numbered."""
    from datetime import datetime
    from app.services import report_pdf
    day = date(2026, 11, 1)
    rep = {"from": day, "to": day, "group": "day",
           "revenue": {"series": [{"bucket": day, "received": 1500000, "refunded": 0, "net": 1500000, "payments": 2}],
                       "received": 1500000, "refunded": 0, "net": 1500000},
           "output_by_type": [{"order_type": "OT3_TEMPLATE", "orders": 3, "quantity": 30, "total_amount": 900000}],
           "rates": {"submitted": 5, "rejected": 1, "reject_rate": 0.2, "jobs_written": 3, "rewrites": 0, "rewrite_rate": 0.0},
           "robots": [],
           "late_completed": {"count": 120, "of_completed": 130, "late_rate": 0.9231,
                              "orders": [{"code": f"ORD-{i:05d}", "eta": day, "completed_on": day, "days_late": 2,
                                          "eta_postponed_days": None} for i in range(120)]}}
    pdf = report_pdf.render(rep, datetime(2026, 11, 10, 9, 30))
    assert pdf[:5] == b"%PDF-"
    assert len(re.findall(rb"/Type\s*/Page\b(?!s)", pdf)) >= 3
    from app.services import report_theme as T
    assert T.pct(0.2) == "20,0%" and T.pct(None) == "–" and T.money(1500000) == "1.500.000" and T.money(-900, True) == "-900 đ"
