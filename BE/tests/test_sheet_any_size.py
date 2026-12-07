"""Paper of any size and its writing area (owner request 2026-11-30, migration 0040).

The owner's example: a small kraft letter, not a whole A4 / A5 / A6, with printed flowers and words at the top and the
bottom and nine dotted lines between them. The robot may write only on those lines. Every number here is a TEST FIXTURE
(an imaginary 112 x 165 mm letter on an imaginary table), not a measurement of a real sheet or robot.
"""
import pytest

from app.domain.text_layout import Margins, PaperGrid
from app.services.motion.plan import MotionConfig
from app.services.motion.validate import Workspace, validate
from app.services.paper_positions import holding_size
from app.services.stroke_ai import text_to_stroke as tts
from app.services.stroke_ai import trajectory as tj
from app.services.stroke_ai.trajectory import Page, Stroke
from tests.test_api_orders import _sql
from tests.test_api_scheduling import _give, _robot, mgr, robot, tech  # noqa: F401
from tests.test_api_technician import CAL_MOTION, M, T, _err, _post
from tests.test_api_workshop import _user, cust, policy, staff, store, wcat  # noqa: F401
from tests.test_paper_positions import A5, SAVED_BODY, _prepared, corners

LETTER = corners(112, 165)
MOTION = CAL_MOTION["frame_transform"]
# The letter: printed decoration 45 mm deep at the top, 40 mm at the bottom; nine lines 8 mm apart from 52 mm down.
AREA = {"sheet_width_mm": 112, "sheet_height_mm": 165, "margin_top_mm": 45, "margin_bottom_mm": 40,
        "margin_left_mm": 10, "margin_right_mm": 10, "line_pitch_mm": 8, "first_line_mm": 52}


@pytest.fixture
def paper_restored(wcat):
    """The test catalogue's A5 paper is shared: put its sheet and specs back after the test."""
    before = _sql("select json_build_object('w', sheet_width_mm, 'h', sheet_height_mm, 's', specs) from paper_types "
                  "where id=:p", p=wcat["paper"])
    yield wcat["paper"]
    _sql("""update paper_types set sheet_width_mm=:w, sheet_height_mm=:h, specs=cast(:s as jsonb) where id=:p returning 1""",
         w=before["w"], h=before["h"], s=__import__("json").dumps(before["s"]), p=wcat["paper"])


def _area(client, who, paper_id, body, base=T):
    return client.put(f"{base}/papers/{paper_id}/writing-area", headers=who, json=body)


# ---------------------------------------------------------------------------------------------- naming a sheet
def test_a_sheet_is_named_by_its_standard_size_or_its_millimetres():
    assert tj.sheet_key(210, 297) == "A4" and tj.sheet_key(112, 165) == "112x165" and tj.sheet_key(112.26, 165) == "112.5x165"
    assert tj.sheet_mm("112x165") == (112.0, 165.0) and tj.sheet_mm("A6") == (105.0, 148.0)
    for bad in ("112.0x165", "A3", "20x100", "300x100", "x", None, "112X165"):
        assert not tj.is_sheet(bad), bad
    with pytest.raises(ValueError):
        tj.sheet_key(220, 300)                                         # larger than an A4
    assert holding_size("112x165") == "A5" and holding_size("100x140") == "A6" and holding_size("297x210") == "A4"
    page = Page("112x165")
    assert (page.width_mm, page.height_mm) == (112.0, 165.0)


def test_a_trajectory_on_a_sheet_of_any_size_is_read_back():
    data = tj.to_dict([Page("112x165", [Stroke([(10.0, 60.0), (100.0, 60.0)])])], {"name": "test"})
    assert data["pages"][0]["paper"] == {"size": "112x165", "width_mm": 112.0, "height_mm": 165.0}
    assert tj.parse(data)[0].paper_size == "112x165"
    data["pages"][0]["strokes"][0]["points"][1] = [130, 60]           # off the 112 mm sheet
    with pytest.raises(Exception):
        tj.parse(data)


def test_text_on_the_letter_stays_in_its_area_and_stands_on_its_lines():
    grid = PaperGrid(safe=Margins(45, 40, 10, 10), line_pitch_mm=8, first_line_mm=52)
    pages = tts.compose_text("Thân gửi bạn,\nCảm ơn bạn rất nhiều vì món quà.", font_name="futural",
                             paper_size="112x165", font_size_mm=5.0, grid=grid)
    pts = [p for page in pages for s in page.strokes for p in s.points]
    assert pages[0].paper_size == "112x165" and pts
    assert min(x for x, _ in pts) >= 10 - 0.5 and max(x for x, _ in pts) <= 112 - 10 + 0.5
    assert min(y for _, y in pts) >= 45 - 0.5 and max(y for _, y in pts) <= 165 - 40 + 0.5


# ---------------------------------------------------------------------------------------------- the robot's check
def _cfg():
    return MotionConfig.from_dict({**MOTION["motion"], "f_target_n": 0.6, "v_max_mm_s": 30}), Workspace.from_dict(MOTION["workspace"])


def test_a_stroke_on_the_printed_decoration_is_refused():
    cfg, ws = _cfg()
    area = Margins(45, 40, 10, 10)
    inside = Page("112x165", [Stroke([(20.0, 60.0), (90.0, 60.0)])])
    rep, plans = validate([inside], LETTER, cfg, ws, writing_area=area)
    assert rep.passed and plans
    edge = Page("112x165", [Stroke([(20.0, 44.6), (90.0, 60.0)])])     # 0.4 mm into the top margin: within the tolerance
    assert validate([edge], LETTER, cfg, ws, writing_area=area)[0].passed
    on_flowers = Page("112x165", [Stroke([(20.0, 30.0), (90.0, 60.0)])])
    rep, plans = validate([on_flowers], LETTER, cfg, ws, writing_area=area)
    assert not rep.passed and [e.code for e in rep.errors] == ["OUTSIDE_WRITING_AREA"] and not plans
    assert validate([on_flowers], LETTER, cfg, ws)[0].passed           # a plain sheet: only its edge counts
    mark = Page("112x165", [Stroke([(20.0, 60.0), (90.0, 60.0)]), Stroke([(5.0, 160.0), (30.0, 160.0)], kind="watermark")])
    assert validate([mark], LETTER, cfg, ws, writing_area=area)[0].passed     # the system's own margin mark


# ---------------------------------------------------------------------------------------------- entering the area
def test_the_technician_enters_the_letter_and_measures_it_apart_from_a5(client, wcat, robot, tech, paper_restored):
    _give(robot, tech[1])
    r = _area(client, tech[0], paper_restored, AREA)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["size"] == "112x165" and out["standard_size"] == "A5" and (out["width_mm"], out["height_mm"]) == (112.0, 165.0)
    assert out["writing_area"]["margin_top_mm"] == 45 and out["writing_area"]["sources"]["line_pitch_mm"] == "MEASURED"
    specs = _sql("select specs from paper_types where id=:p", p=paper_restored)
    assert specs["first_line_mm"]["value"] == 52 and specs["first_line_mm"]["source"] == "MEASURED"
    assert _sql("select count(*) from audit_logs where action='PAPER_WRITING_AREA_SET' and entity_id=:p", p=paper_restored) >= 1

    listed = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()
    letter = next(s for s in listed["sizes"] if s["size"] == "112x165")
    assert letter["custom"] and letter["standard_size"] == "A5" and paper_restored in letter["paper_ids"]
    assert [s["size"] for s in listed["sizes"][:3]] == ["A4", "A5", "A6"]
    paper = next(p for p in listed["papers"] if p["id"] == paper_restored)
    assert paper["size"] == "112x165" and paper["writing_area"]["line_pitch_mm"] == 8

    r = client.post(f"{T}/robots/{robot}/paper-positions", headers=tech[0],
                    json={"paper_size": "112x165", "probe_points": A5, "frame_transform": MOTION})
    assert r.status_code == 422 and _err(r) == "SHEET_SIZE_MISMATCH"             # A5 corners are not the letter
    letter_row = client.post(f"{T}/robots/{robot}/paper-positions", headers=tech[0],
                             json={"paper_size": "112x165", "probe_points": LETTER, "frame_transform": MOTION})
    assert letter_row.status_code == 201, letter_row.text
    assert letter_row.json()["paper_size"] == "112x165" and letter_row.json()["standard_size"] == "A5"
    a5 = client.post(f"{T}/robots/{robot}/paper-positions", headers=tech[0],
                     json={"paper_size": "A5", "probe_points": A5, "frame_transform": MOTION})
    assert a5.status_code == 201                                                  # both in use: they lie differently
    in_use = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()["positions"]
    assert sorted(p["paper_size"] for p in in_use) == ["112x165", "A5"]
    check = client.post(f"{T}/robots/{robot}/paper-positions/check", headers=tech[0],
                        json={"paper_size": "112x165", "probe_points": LETTER})
    assert check.status_code == 200 and check.json()["ok"] and check.json()["width_mm"] == 112.0


@pytest.mark.parametrize("body, code", [
    ({**AREA, "sheet_height_mm": None}, "SHEET_SIZE_INCOMPLETE"),
    ({**AREA, "sheet_width_mm": 160, "sheet_height_mm": 220}, "SHEET_LARGER_THAN_SIZE"),      # an A5 paper
    ({**AREA, "first_line_mm": None}, "RULING_INCOMPLETE"),
    ({**AREA, "margin_top_mm": 80, "margin_bottom_mm": 80}, "WRITING_AREA_TOO_SMALL"),
    ({**AREA, "first_line_mm": 30}, "RULING_OUTSIDE_AREA"),                                   # on the printed flowers
])
def test_a_writing_area_that_cannot_be_right_is_refused(client, wcat, tech, paper_restored, body, code):
    before = _sql("select specs from paper_types where id=:p", p=paper_restored)
    r = _area(client, tech[0], paper_restored, body)
    assert r.status_code == 422 and _err(r) == code, r.text
    assert _sql("select specs from paper_types where id=:p", p=paper_restored) == before


def test_a_field_left_empty_is_removed_and_other_specs_stay(client, wcat, tech, mgr, paper_restored):
    _sql("""update paper_types set specs = specs || '{"tone_hex": {"value": "#C8A27A", "source": "ASSUMED"}}'::jsonb
            where id=:p returning 1""", p=paper_restored)
    assert _area(client, tech[0], paper_restored, AREA).status_code == 200
    r = _area(client, mgr, paper_restored, {"margin_top_mm": 12}, base=M)              # the Manager may do it too
    assert r.status_code == 200 and r.json()["size"] == "A5"                          # no sheet size: the whole A5
    specs = _sql("select specs from paper_types where id=:p", p=paper_restored)
    assert specs["margin_top_mm"]["value"] == 12 and "line_pitch_mm" not in specs and "margin_left_mm" not in specs
    assert specs["tone_hex"]["value"] == "#C8A27A"
    assert _area(client, tech[0], 999999999, AREA).status_code == 404


# ---------------------------------------------------------------------------------------------- the job
def test_a_job_on_the_letter_takes_its_position_and_is_refused_outside_its_area(client, cust, staff, mgr, wcat, robot,
                                                                                 tech, store, paper_restored):
    # The letter is measured BEFORE the order is taken (owner 2026-12-06: the sheet of a paper cannot change while open orders
    # are written on it, their sketch is laid out for the old sheet), so the sketch and the job are on 112 x 165.
    assert _area(client, tech[0], paper_restored, AREA).status_code == 200
    oid, jid = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    r = _area(client, tech[0], paper_restored, {**AREA, "sheet_width_mm": 110, "sheet_height_mm": 160})
    assert r.status_code == 409 and r.json()["error"]["code"] == "PAPER_SHEET_IN_USE", r.text
    assert r.json()["error"]["details"]["sheet"] == "112x165"
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["paper_size"] == "112x165" and d["saved_position"] is None and d["sheet_mismatch"] is None
    r = _post(client, tech, jid, "calibration/saved", SAVED_BODY)
    assert r.status_code == 409 and r.json()["error"]["details"]["paper_size"] == "112x165"
    client.post(f"{T}/robots/{robot}/paper-positions", headers=tech[0],
                json={"paper_size": "A5", "probe_points": A5, "frame_transform": MOTION})          # not the letter's
    assert client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["saved_position"] is None
    pid = client.post(f"{T}/robots/{robot}/paper-positions", headers=tech[0],
                      json={"paper_size": "112x165", "probe_points": LETTER, "frame_transform": MOTION}).json()["id"]
    assert client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["saved_position"]["id"] == pid
    cal = _post(client, tech, jid, "calibration/saved", SAVED_BODY, status=201).json()
    assert cal["probe_points"] == LETTER

    # Inside the area: the server's own check passes.
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)
    report = _sql("select simulation_report->'server_validation' from production_jobs where id=:j", j=jid)
    assert report["status"] == "PASS", report

    # A left margin that reaches past the sketch's first strokes: the server refuses it, whatever the client said.
    raw = store.read(_sql("select s.trajectory_uri from production_jobs j join sketches s on s.id = j.sketch_id "
                          "where j.id=:j", j=jid))
    xs = [p[0] for page in __import__("json").loads(raw)["pages"] for s in page["strokes"] for p in s["points"]]
    assert _area(client, tech[0], paper_restored, {**AREA, "margin_left_mm": round(min(xs) + 2, 1)}).status_code == 200
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)
    report = _sql("select simulation_report->'server_validation' from production_jobs where id=:j", j=jid)
    assert report["status"] == "FAIL" and "OUTSIDE_WRITING_AREA" in {e["code"] for e in report["errors"]}, report
    assert _post(client, tech, jid, "start").status_code == 409
