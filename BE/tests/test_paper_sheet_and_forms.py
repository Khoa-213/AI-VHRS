"""Owner requests of 2026-11-30, second batch:

* migration 0041 (on 0040's sheet of any size): a paper is filed under a size class (A4 ... A8, B5, B6, DL, SQ150) and an
  orientation, with the sheet's measured size; the sketch, the trajectory and the robot calibration use that real sheet,
  and a ruled paper's printed lines are given in robot coordinates;
* the add forms ask only what the system cannot know: codes are given (PAP-A8-001, PEN-GEL-001, TPL-001, ROB-01), a pen
  takes its category's force preset, a staff account gets a readable first password that must be changed (0042);
* the follow-up audit (docs/audit/10): FU-01 halting a robot during maintenance, FU-02 protection switches ask for the
  password, FU-04 payOS codes, FU-06 announcement e-mails.

Coordinates are TEST FIXTURES of an imaginary sheet on an imaginary table, not measurements of a robot or a paper.
"""
import pytest

from app.core import runtime_switches as rs
from app.domain import catalog_codes
from app.services.stroke_ai import text_to_stroke as tts
from app.services.stroke_ai import trajectory as tj
from tests.conftest import PASSWORD, fresh_code, login, make_account
from tests.test_api_orders import API, _sql
from tests.test_api_scheduling import _give, mgr, robot, tech  # noqa: F401
from tests.test_api_technician import CHECKLIST, M, T, _err, _post
from tests.test_api_workshop import _user, cust, policy, staff, store, wcat  # noqa: F401
from tests.test_paper_positions import MOTION, SAVED_BODY, _prepared, corners

A = f"{API}/admin"
WHY = "Kiểm tra theo audit bổ sung"


# ---------------------------------------------------------------------------------------------- the sheet itself
def test_a_class_and_orientation_name_the_sheet_and_the_layout_uses_it():
    assert tj.nominal_mm("A8", "LANDSCAPE") == (74.0, 52.0) and tj.nominal_mm("A8") == (52.0, 74.0)
    assert tj.class_mismatch("A8", 75, 51, "LANDSCAPE") is None                     # the owner's card: 1 mm over is fine
    assert "ngang" in tj.class_mismatch("A8", 51, 75, "LANDSCAPE")                  # width and height swapped
    assert "lớn hơn" in tj.class_mismatch("A8", 90, 51, "LANDSCAPE")                # not an A8
    assert tj.class_mismatch("A5", 112, 165, "PORTRAIT") is None                    # a smaller letter filed under the size that holds it
    card = tj.sheet_key(75, 51)
    assert card == "75x51" and tj.sheet_mm(card) == (75.0, 51.0)
    pages = tts.compose_text("Chúc mừng sinh nhật", font_name="futural", paper_size=card, font_size_mm=5.0)
    assert pages and pages[0].width_mm == 75.0 and pages[0].height_mm == 51.0
    xs = [x for s in pages[0].strokes for x, _ in s.points]
    ys = [y for s in pages[0].strokes for _, y in s.points]
    assert max(xs) <= 75.0 and max(ys) <= 51.0 and max(xs) > 52.0                   # laid out across the card lying down
    assert tj.parse(tj.to_dict(pages, {"name": "test"}))[0].paper_size == "75x51"


def test_the_old_codes_are_renamed_by_one_table():
    """Migration 0043 and the scripts (catalog_codes.LEGACY_CODES) carry the same old -> new table."""
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0043_catalog_codes.py"
    spec = importlib.util.spec_from_file_location("m0043", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.RENAMES == catalog_codes.LEGACY_CODES
    assert catalog_codes.current("GEL05") == "PEN-GEL-001" and catalog_codes.current("gel05") == "PEN-GEL-001"
    assert catalog_codes.current("PEN-GEL-001") == "PEN-GEL-001" and catalog_codes.current("whatever") == "whatever"
    for table, pairs in catalog_codes.LEGACY_CODES.items():
        prefix = {"paper_types": "PAP-", "pen_types": "PEN-", "templates": "TPL-", "robots": "ROB-"}[table]
        assert all(new.startswith(prefix) and catalog_codes.next_code(new.rsplit("-", 1)[0] + "-", [new]) != new
                   for new in pairs.values())


def test_codes_follow_the_owner_format_and_never_fill_a_gap():
    assert catalog_codes.next_code("PAP-A8-", []) == "PAP-A8-001"
    assert catalog_codes.next_code("PAP-A8-", ["PAP-A8-001", "PAP-A8-007", "PAP-A4-020", "A8-OLD"]) == "PAP-A8-008"
    assert catalog_codes.next_code(catalog_codes.pen_prefix("FOUNTAIN"), []) == "PEN-FTN-001"
    assert catalog_codes.next_code("ROB-", ["ROB-01", "ROB-02"]) == "ROB-03"
    assert catalog_codes.next_code("TPL-", ["TPL-999"]) == "TPL-1000"


# ---------------------------------------------------------------------------------------------- the Manager's forms
def test_a_new_paper_needs_no_code_and_keeps_its_measured_size_and_ruling(client, mgr):
    taken = list(_rows("select code from paper_types where code like 'PAP-A8-%'"))
    body = {"name": "Thiệp sinh nhật test", "gsm": 250, "surface": "CARD", "size": "A8", "orientation": "LANDSCAPE",
            "sheet_width_mm": 75, "sheet_height_mm": 51, "unit_price": 5000, "stock_qty": 20,
            "writing": {"margin_top_mm": 6, "margin_bottom_mm": 5, "first_line_mm": 14, "line_pitch_mm": 8}}
    r = client.post(f"{M}/papers", headers=mgr, json=body)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["code"] == catalog_codes.next_code("PAP-A8-", taken)
    _as_test("paper_types", p["id"])
    assert (p["sheet"], p["sheet_mm"], p["sheet_measured"], p["orientation"]) == ("75x51", [75.0, 51.0], True, "LANDSCAPE")
    assert p["specs"]["line_pitch_mm"]["source"] == "MEASURED" and p["specs"]["first_line_mm"]["value"] == 14
    assert p["writing"]["line_pitch_mm"] == 8 and p["stock_qty"] == 20
    shop = next(x for x in client.get(f"{API}/catalog/papers").json() if x["id"] == p["id"])
    assert shop["sheet"] == "75x51" and shop["orientation"] == "LANDSCAPE"        # the web app reads the real sheet too

    for wrong, code in (({"orientation": "PORTRAIT"}, "SHEET_SIZE_NOT_IN_CLASS"),     # 75 wide is not an upright card
                        ({"sheet_width_mm": 95}, "SHEET_SIZE_NOT_IN_CLASS"),
                        ({"writing": {"first_line_mm": 60, "line_pitch_mm": 8}}, "RULING_OFF_SHEET")):
        r = client.post(f"{M}/papers", headers=mgr, json={**body, **wrong})
        assert r.status_code == 422 and _err(r) == code, (wrong, r.text)
    r = client.post(f"{M}/papers", headers=mgr, json={**body, "sheet_width_mm": None})
    assert r.status_code == 422                                                    # both sides or neither

    # turned upright: the measured size must follow, and it can be forgotten (nominal again)
    r = client.patch(f"{M}/papers/{p['id']}", headers=mgr, json={"orientation": "PORTRAIT"})
    assert r.status_code == 422 and _err(r) == "SHEET_SIZE_NOT_IN_CLASS"
    r = client.patch(f"{M}/papers/{p['id']}", headers=mgr, json={"orientation": "PORTRAIT", "sheet_width_mm": 51,
                                                                  "sheet_height_mm": 75})
    assert r.status_code == 200 and r.json()["sheet"] == "51x75"
    r = client.patch(f"{M}/papers/{p['id']}", headers=mgr, json={"clear_measured_size": True})
    assert (r.json()["sheet"], r.json()["sheet_measured"]) == ("52x74", False)    # the class's nominal size, upright
    r = client.patch(f"{M}/papers/{p['id']}", headers=mgr, json={"writing": {"line_pitch_mm": 9, "first_line_mm": 12}})
    assert r.status_code == 200 and r.json()["specs"]["line_pitch_mm"]["value"] == 9
    # leave no sheet of its own behind: the position screens of other tests list the sheet of every paper entered
    _sql("update paper_types set size = 'A5', is_active = false where id = :i returning id", i=p["id"])


def test_a_new_pen_takes_its_category_preset_and_is_marked_so(client, mgr):
    r = client.post(f"{M}/pens", headers=mgr, json={"name": "Bút gel test", "category": "GEL", "stroke_width_mm": 0.5})
    assert r.status_code == 201, r.text
    pen = r.json()
    _as_test("pen_types", pen["id"])
    assert pen["code"].startswith("PEN-GEL-") and float(pen["f_target_n"]) == 0.6 and float(pen["v_max_mm_s"]) == 30
    assert pen["specs"]["force_profile"]["value"] == "PRESET" and pen["specs"]["force_profile"]["source"] == "ASSUMED"
    r = client.patch(f"{M}/pens/{pen['id']}", headers=mgr, json={"f_target_n": 0.7})
    assert r.json()["specs"]["force_profile"]["value"] == "MEASURED"               # the pen's own value now
    r = client.post(f"{M}/pens", headers=mgr, json={"name": "Bút lông test", "category": "BRUSH", "stroke_width_mm": 2})
    assert r.status_code == 422 and _err(r) == "PEN_PRESET_MISSING"                 # no seed pen of that kind: no invented value
    r = client.post(f"{M}/pens", headers=mgr, json={"name": "Bút lông test", "category": "BRUSH", "stroke_width_mm": 2,
                                                    "f_target_n": 0.5, "f_min_n": 0.3, "f_max_n": 0.7, "f_hard_n": 2,
                                                    "v_max_mm_s": 15})
    assert r.status_code == 201 and r.json()["code"].startswith("PEN-BRS-")
    _as_test("pen_types", r.json()["id"])


def test_a_template_and_a_robot_get_their_code(client, mgr):
    r = client.post(f"{M}/templates", headers=mgr, json={"name": "Mẫu test", "kind": "SINGLE_LINE_FONT",
                                                         "font_uri": "hershey:futural"})
    assert r.status_code == 201 and r.json()["code"].startswith("TPL-"), r.text
    _as_test("templates", r.json()["id"])
    r = client.post(f"{M}/robots", headers=mgr, json={"is_simulated": True, "status": "MAINTENANCE"})
    assert r.status_code == 201 and r.json()["code"].startswith("ROB-"), r.text
    _as_test("robots", r.json()["id"])


# ---------------------------------------------------------------------------------------------- staff accounts (0041)
def test_a_staff_account_gets_a_first_password_it_must_change(client):
    admin = {"Authorization": f"Bearer {login(client, make_account('ADMIN'))['access_token']}"}
    email = f"pytest_first_{_rows('select count(*) from accounts')[0]}@example.com"
    r = client.post(f"{A}/accounts", headers=admin, json={"email": email, "full_name": "NV mới", "role": "STAFF"})
    assert r.status_code == 201, r.text
    first = r.json()["temporary_password"]
    assert first.startswith("Vhrs-") and r.json()["must_change_password"] is True
    h = {"Authorization": f"Bearer {login(client, email, first)['access_token']}"}
    assert client.get(f"{API}/me", headers=h).json()["must_change_password"] is True
    r = client.get(f"{API}/workshop/orders", headers=h)
    assert r.status_code == 403 and _err(r) == "PASSWORD_CHANGE_REQUIRED"
    r = client.post(f"{API}/me/change-password", headers=h, json={"current_password": first, "new_password": first})
    assert r.status_code == 422 and _err(r) == "SAME_PASSWORD"
    assert client.post(f"{API}/me/change-password", headers=h,
                       json={"current_password": first, "new_password": "DoiMatKhau123"}).status_code == 204
    h = {"Authorization": f"Bearer {login(client, email, 'DoiMatKhau123')['access_token']}"}
    assert client.get(f"{API}/workshop/orders", headers=h).status_code == 200
    typed = client.post(f"{A}/accounts", headers=admin, json={"email": "x" + email, "password": PASSWORD,
                                                              "full_name": "NV", "role": "STAFF"}).json()
    assert typed["temporary_password"] is None and typed["must_change_password"] is True


# ---------------------------------------------------------------------------------------------- calibration on the real sheet
def _measure_paper(client, mgr, paper_id, **body):
    r = client.patch(f"{M}/papers/{paper_id}", headers=mgr, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_job_calibrates_on_its_papers_measured_sheet(client, cust, staff, mgr, wcat, robot, tech):
    """The test paper is A5 (148 x 210); measured, it is 147 x 209 and ruled."""
    _measure_paper(client, mgr, wcat["paper"], sheet_width_mm=147, sheet_height_mm=209,
                   writing={"first_line_mm": 30, "line_pitch_mm": 10, "margin_left_mm": 12, "margin_right_mm": 12,
                            "margin_bottom_mm": 20})
    _give(robot, tech[1])
    oid, jid = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["sheet"] == {"sheet": "147x209", "size": "A5", "orientation": "PORTRAIT", "width_mm": 147.0, "height_mm": 209.0,
                          "measured": True}
    assert d["ruled_lines"] == [] and d["saved_position"] is None                  # not calibrated, never measured here
    assert d["sheet_mismatch"] is None                                              # the sketch was laid out for 147 x 209
    r = _post(client, tech, jid, "calibration/saved", SAVED_BODY)
    assert r.status_code == 409 and _err(r) == "PAPER_POSITION_MISSING"

    # measured for this job: the four corners, fitted to 147 x 209 and saved for the next job on this sheet
    r = _post(client, tech, jid, "calibration", {"checklist": CHECKLIST, "force_zero_offset": 0.02,
                                                  "probe_points": corners(147, 209), "frame_transform": MOTION,
                                                  "save_position": True})
    assert r.status_code == 201, r.text
    pos = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()["positions"][0]
    assert (pos["paper_size"], pos["standard_size"], pos["width_mm"], pos["height_mm"]) == ("147x209", "A5", 147.0, 209.0)
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["saved_position"]["id"] == pos["id"]
    lines = d["ruled_lines"]
    assert [ln["y_mm"] for ln in lines] == [30.0 + 10 * k for k in range(len(lines))] and lines[-1]["y_mm"] <= 209 - 20
    first = lines[0]
    # the sheet's top edge lies at robot y = 209 and its y axis runs down: the first line is 30 mm below it
    assert first["start"]["x"] == pytest.approx(12, abs=0.05) and first["end"]["x"] == pytest.approx(135, abs=0.05)
    assert first["start"]["y"] == pytest.approx(179, abs=0.05)

    # the next calibration takes the saved corners, fitted again to the paper's real sheet
    cal = _post(client, tech, jid, "calibration/saved", SAVED_BODY, status=201).json()
    assert cal["probe_points"][1]["x"] == pytest.approx(147, abs=0.01)

    # Owner 2026-12-06: the paper cannot be measured again (2 mm smaller on each side) while this order is written on it: its
    # sketch and the job's trajectory are laid out for 147 x 209. The answer names the order; name and price still change.
    r = client.patch(f"{M}/papers/{wcat['paper']}", headers=mgr, json={"sheet_width_mm": 145, "sheet_height_mm": 207})
    assert r.status_code == 409 and _err(r) == "PAPER_SHEET_IN_USE", r.text
    details = r.json()["error"]["details"]
    assert _sql("select code from orders where id=:o", o=oid) in details["orders"]
    assert (details["sheet"], details["new_sheet"]) == ("147x209", "145x207")
    # (the class alone could still change: the measured sheet, which the robot writes, would stay 147 x 209)
    for body in ({"orientation": "LANDSCAPE", "sheet_width_mm": 209, "sheet_height_mm": 147}, {"clear_measured_size": True}):
        assert _err(client.patch(f"{M}/papers/{wcat['paper']}", headers=mgr, json=body)) == "PAPER_SHEET_IN_USE"
    assert _measure_paper(client, mgr, wcat["paper"], name="Giay test A5 doi ten", unit_price=9500)["name"] == "Giay test A5 doi ten"
    assert client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["sheet"]["sheet"] == "147x209"

    # the sheet changed anyway (by SQL here, as a change made before that rule): the job says so and will not calibrate on
    # a sheet its trajectory was not laid out for, by saved position or by measured corners
    _sql("update paper_types set sheet_width_mm=145, sheet_height_mm=207 where id=:p returning id", p=wcat["paper"])
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["sheet"]["sheet"] == "145x207"
    assert d["sheet_mismatch"] == {"sketch": ["147x209"], "paper": "145x207", "paper_mm": [145.0, 207.0]}
    for path, body in (("calibration/saved", SAVED_BODY),
                       ("calibration", {"checklist": CHECKLIST, "force_zero_offset": 0.02, "probe_points": corners(145, 207),
                                        "frame_transform": MOTION})):
        r = _post(client, tech, jid, path, body)
        assert r.status_code == 409 and _err(r) == "PAPER_SIZE_MISMATCH", r.text
    assert _sql("select count(*) from calibrations where job_id=:j and is_valid", j=jid) == 1   # the one measured above
    # back to plain A5 for the module's other tests (by SQL: the rule above refuses the change while this order is open)
    _sql("update paper_types set sheet_width_mm=null, sheet_height_mm=null where id=:p returning id", p=wcat["paper"])


# ---------------------------------------------------------------------------------------------- the follow-up audit
@pytest.fixture
def switches():
    mem = rs.MemoryStore()
    old = rs.use_store(mem)
    yield mem
    rs.use_store(old)


def test_fu01_a_robot_can_be_halted_during_maintenance(client, robot, tech, switches):
    admin = {"Authorization": f"Bearer {login(client, make_account('ADMIN'))['access_token']}"}
    manager = _user(client, "MANAGER")[0]
    _give(robot, tech[1])
    r = client.put(f"{A}/runtime-switches/maintenance_mode", headers=admin,
                   json={"value": "all", "reason": WHY, "password": PASSWORD})
    assert r.status_code == 200, r.text
    try:
        for who, url in ((tech[0], f"{T}/robot-commands"), (manager, f"{M}/robots/{robot}/robot-commands")):
            halt = client.post(url, headers=who, json={"kind": "STOP", "robot_id": robot})
            assert _err(halt) != "MAINTENANCE", halt.text                           # through the gate (the agent is offline here)
            run = client.post(url, headers=who, json={"kind": "RUN", "robot_id": robot})
            assert run.status_code == 503 and _err(run) == "MAINTENANCE"
            assert run.json()["error"]["details"]["allowed"] == ["PAUSE", "STOP"]
        # FU-11: watching the robots and their alerts goes on (the desktop E-Stop takeover reads robot-status)
        for who, url in ((tech[0], f"{T}/robot-status"), (tech[0], f"{T}/robots"), (tech[0], f"{T}/robots/{robot}/live"),
                         (tech[0], f"{T}/alerts"), (manager, f"{M}/robot-status"), (manager, f"{M}/alerts"),
                         (manager, f"{M}/robots/{robot}/live")):
            r = client.get(url, headers=who)
            assert r.status_code != 503, (url, r.text)
        # the desktop app renews the agent's key every 3 h, maintenance or not (Fable review 2026-11-30)
        r = client.post(f"{T}/robots/{robot}/agent-session", headers=tech[0], json={"instance_id": "pytest-desktop-01"})
        assert r.status_code != 503, r.text
        r = client.get(f"{T}/jobs", headers=tech[0])
        assert r.status_code == 503 and _err(r) == "MAINTENANCE"                   # everything else still waits
        r = client.get(f"{M}/robot-charts", headers=manager)
        assert r.status_code == 503 and _err(r) == "MAINTENANCE"
    finally:
        client.put(f"{A}/runtime-switches/maintenance_mode", headers=admin,
                   json={"value": "off", "reason": WHY, "password": PASSWORD})


def test_a_technician_whose_password_was_reset_can_still_halt_the_robot(client, robot, tech, switches):
    """Fable review 2026-11-30: an Admin resets a technician's password in the middle of a run."""
    admin = {"Authorization": f"Bearer {login(client, make_account('ADMIN'))['access_token']}"}
    _give(robot, tech[1])
    _sql("update accounts set must_change_password = true where id = :i returning id", i=tech[1])
    try:
        halt = client.post(f"{T}/robot-commands", headers=tech[0], json={"kind": "STOP", "robot_id": robot})
        assert _err(halt) != "PASSWORD_CHANGE_REQUIRED", halt.text
        run = client.post(f"{T}/robot-commands", headers=tech[0], json={"kind": "RUN", "robot_id": robot})
        assert run.status_code == 403 and _err(run) == "PASSWORD_CHANGE_REQUIRED"
        assert client.get(f"{T}/robot-status", headers=tech[0]).status_code == 200
        r = client.get(f"{T}/jobs", headers=tech[0])
        assert r.status_code == 403 and _err(r) == "PASSWORD_CHANGE_REQUIRED"
        client.put(f"{A}/runtime-switches/maintenance_mode", headers=admin,
                   json={"value": "all", "reason": WHY, "password": PASSWORD})
        r = client.post(f"{API}/me/change-password", headers=tech[0], json={"current_password": PASSWORD,
                                                                             "new_password": PASSWORD})
        assert r.status_code != 503 and _err(r) == "SAME_PASSWORD", r.text      # reaches the route during the maintenance
    finally:
        client.put(f"{A}/runtime-switches/maintenance_mode", headers=admin,
                   json={"value": "off", "reason": WHY, "password": PASSWORD})
        _sql("update accounts set must_change_password = false where id = :i returning id", i=tech[1])


@pytest.mark.parametrize("key, value", [("motion_validation_required", False), ("max_failed_logins", 20),
                                        ("lockout_minutes", 1), ("refresh_token_ttl_days", 90), ("otp_daily_limit", 20)])
def test_fu02_switches_that_weaken_a_protection_ask_for_the_password(client, switches, key, value):
    admin = {"Authorization": f"Bearer {login(client, make_account('ADMIN'))['access_token']}"}
    r = client.put(f"{A}/runtime-switches/{key}", headers=admin, json={"value": value})
    assert r.status_code == 422 and _err(r) == "REASON_REQUIRED", r.text
    r = client.put(f"{A}/runtime-switches/{key}", headers=admin, json={"value": value, "reason": WHY, "password": PASSWORD})
    assert r.status_code == 200, r.text


def test_fu04_payos_codes_of_one_process_never_repeat():
    from app.integrations.payos import PayosGateway
    gw = PayosGateway.__new__(PayosGateway)
    codes = [int(gw.new_txn_id()) for _ in range(5000)]
    assert len(set(codes)) == len(codes) and codes == sorted(codes) and max(codes) < 2 ** 53


def test_fu06_an_announcement_by_email_is_capped(client, monkeypatch):
    from app.services import admin_system
    admin = {"Authorization": f"Bearer {login(client, make_account('ADMIN'))['access_token']}"}
    monkeypatch.setattr(admin_system.AdminSystemService, "ANNOUNCE_EMAIL_MAX", 0)
    monkeypatch.setattr(admin_system.AdminSystemService, "_audience", lambda self, roles: [1])
    r = client.post(f"{A}/announcements", headers=admin, json={"title": "Thông báo", "body": "Nội dung thử", "roles": ["STAFF"],
                                                              "email": True, "password": PASSWORD})
    assert r.status_code == 422 and _err(r) == "TOO_MANY_EMAIL_RECIPIENTS", r.text


def _rows(stmt: str):
    from sqlalchemy import text

    from app.db.session import get_engine
    with get_engine().begin() as c:
        return [row[0] for row in c.execute(text(stmt))]


def _as_test(table: str, row_id: int) -> None:
    """A row made with a system-given code is renamed to this session's test prefix, so the session clean-up removes it and
    no test row keeps a real-looking code (PAP-A8-001) that a later real row would count from."""
    _sql(f"update {table} set code = :c where id = :i returning id", c=fresh_code(), i=row_id)


def test_the_manager_picks_a_template_font_from_a_list(client, mgr):
    """2026-11-30: no font_uri to type; every font in the list is accepted by POST /templates."""
    fonts = client.get(f"{M}/templates/fonts", headers=mgr)
    assert fonts.status_code == 200, fonts.text
    rows = fonts.json()
    hershey = [f for f in rows if f["source"] == "hershey"]
    assert {f["name"] for f in hershey} >= {"futural", "cursive", "scripts"}
    assert all(f["font_uri"] == f"hershey:{f['name']}" and f["kind"] == "SINGLE_LINE_FONT" for f in hershey)
    assert all(f["font_uri"].startswith("outline:fonts/") for f in rows if f["source"] == "outline")
    pick = next(f for f in hershey if f["name"] == "cursive")
    r = client.post(f"{M}/templates", headers=mgr, json={"name": "Mẫu chọn từ danh sách", "kind": pick["kind"], "font_uri": pick["font_uri"]})
    assert r.status_code == 201, r.text
    _as_test("templates", r.json()["id"])
    again = {f["font_uri"]: f["used_by"] for f in client.get(f"{M}/templates/fonts", headers=mgr).json()}
    assert again[pick["font_uri"]] == pick["used_by"] + 1
