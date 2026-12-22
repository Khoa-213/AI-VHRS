"""OT-2 Phase O2 (owner approved 2026-11-20): the handwriting sample sheet and the customer / Manager style flow.

The sheet photos here are synthetic: the sheet is drawn at its own millimetres (corner squares, page slot, box borders), each
box gets the Hershey glyph of its character at the printed baseline / x-height, then the page is warped as by a hand-held
camera, blurred and JPEG-compressed. That checks the geometry of the reader (right character in the right box, coordinates
in x-height units from the printed baseline), not how real handwriting reads; real sheets are measured separately (O2).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import cv2
import numpy as np
import pytest

from app.core.errors import AppError
from app.integrations.storage import InMemoryStorage
from app.main import app
from app.api.v1.orders import optional_storage
from app.services import background_jobs as bj
from app.services.stroke_ai import sample_sheet as ss
from app.services.stroke_ai.text_to_stroke import HersheySource
from tests.conftest import auth
from tests.test_api_orders import API, _sql

SKIP, OVER = "p1c05", "p1c10"
HU = ss.XH_MM / 14.0                    # Hershey futural: x-height 14 units, baseline at y = 9


# "k" / "K" as a hand writes them: the stem, then the arm and the leg in one stroke. The Hershey shape (the leg starting from
# the middle of the arm) loses the arm in the tracer: see test_a_letter_the_tracer_reads_in_part_is_not_ok.
HAND_K = {"k": [[(4, -12), (4, 9)], [(14, -5), (5, 3), (15, 9)]], "K": [[(4, -12), (4, 9)], [(18, -12), (5, 0), (18, 9)]]}


def _drawn(ch: str) -> list[list[tuple[float, float]]]:
    """The Hershey glyph of a box in Hershey units; marks lifted clear of the letter (a writer's gap)."""
    if ch in HAND_K:
        return HAND_K[ch]
    g = HersheySource("futural").char(ch)
    lift = lambda s: [(x, y - (2.5 if min(v for _, v in s) < 0 else -1.0)) for x, y in s]   # noqa: E731
    return g.base + [lift(m) for m in g.marks + g.tones]


def _x_offset(cell, polys, shift=0.0) -> float:
    xs = [x for s in polys for x, _ in s]
    return cell.x + (ss.BOX - (max(xs) - min(xs)) * HU) / 2 - min(xs) * HU + shift


def _draw_page(page: int, skip=(), overflow=()) -> np.ndarray:
    P = ss.PX_PER_MM
    img = np.full((int(ss.PAGE_H * P), int(ss.PAGE_W * P)), 250, np.uint8)
    for x, y in ss.MARK_AT:
        cv2.rectangle(img, (int(x * P), int(y * P)), (int((x + ss.MARK) * P), int((y + ss.MARK) * P)), 0, -1)
    for i, (x, y) in enumerate(ss.SLOTS_AT):
        cv2.rectangle(img, (int(x * P), int(y * P)), (int((x + ss.SLOT) * P), int((y + ss.SLOT) * P)), 0,
                      -1 if i + 1 == page else 3)
    for c in (c for c in ss.layout() if c.page == page):
        cv2.rectangle(img, (int(c.x * P), int(c.y * P)), (int((c.x + ss.BOX) * P), int((c.y + ss.BOX) * P)), 150, 2)
        cv2.putText(img, "x", (int(c.x * P) + 80, int((c.y - 1) * P)), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2)
        if c.id in skip:
            continue
        polys = _drawn(c.char)
        ox = _x_offset(c, polys, 8.0 if c.id in overflow else 0.0)
        for s in polys:
            pts = np.array([[(ox + x * HU) * P, (c.y + ss.BASELINE + (y - 9) * HU) * P] for x, y in s], np.int32)
            cv2.polylines(img, [pts], False, 20, 5)
    return img


def _photo(img: np.ndarray) -> bytes:
    h, w = img.shape
    d = 0.03 * w
    src = np.float32([[0, 0], [w, 0], [0, h], [w, h]])
    dst = np.float32([[d, d * 1.5], [w - d * 0.5, d], [d * 0.3, h - d], [w - d, h - d * 0.4]]) + 200
    out = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (w + 400, h + 400), borderValue=90)  # dark desk
    out = cv2.resize(cv2.GaussianBlur(out, (3, 3), 0), None, fx=0.75, fy=0.75)
    return cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


@lru_cache(maxsize=None)
def photo(page: int, flawed: bool = True) -> bytes:
    return _photo(_draw_page(page, skip={SKIP} if flawed else set(), overflow={OVER} if flawed else set()))


@lru_cache(maxsize=None)
def read(page: int, flawed: bool = True) -> dict:
    return ss.read_page(photo(page, flawed), page)


def _cloud(strokes, step=0.03) -> np.ndarray:
    pts = []
    for s in strokes:
        s = np.asarray(s, float)
        seg = np.linalg.norm(np.diff(s, axis=0), axis=1) if len(s) > 1 else np.zeros(0)
        cum = np.concatenate([[0], np.cumsum(seg)])
        t = np.linspace(0, cum[-1], max(2, int(cum[-1] / step) + 1))
        pts.append(np.stack([np.interp(t, cum, s[:, 0]), np.interp(t, cum, s[:, 1])], 1))
    return np.concatenate(pts)


def _chamfer(a, b) -> float:
    d = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    return float(max(d.min(1).mean(), d.min(0).mean()))


# ---------------------------------------------------------------------------------------------------------------------
def test_the_sheet_layout_and_pdf():
    cells = ss.layout()
    assert ss.pages() == 3 and len(cells) == 194 and len({c.id for c in cells}) == 194
    for c in cells:                                   # every box on the paper, clear of the corner squares and the header
        assert 10 < c.x and c.x + ss.BOX < ss.PAGE_W - 10 and 30 < c.y and c.y + ss.BOX < ss.PAGE_H - 17
    t = ss.targets()
    assert len(t) == 86 and "ơ" in t and "Đ" in t and "acute" in t and "á" not in t
    pdf = ss.sheet_pdf()
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page\r") + pdf.count(b"/Type /Page ") \
        + pdf.count(b"/Type /Page>") >= 3


def test_a_photographed_page_puts_each_box_s_strokes_in_x_height_units_from_its_baseline():
    r = read(1)
    by = {c["cell"]: c for c in r["cells"]}
    assert by[SKIP]["status"] == "EMPTY" and by[OVER]["status"] == "OVERFLOW"
    assert all(c["status"] == "OK" for c in r["cells"] if c["cell"] not in (SKIP, OVER))
    worst = 0.0
    for cell in (c for c in ss.layout() if c.page == 1 and c.id not in (SKIP, OVER)):
        polys = _drawn(cell.char)
        ox = _x_offset(cell, polys)
        truth = [[((ox + x * HU - cell.x) / ss.XH_MM, (y - 9) * HU / ss.XH_MM) for x, y in s] for s in polys]
        worst = max(worst, _chamfer(_cloud(by[cell.id]["strokes"]), _cloud(truth)))
    assert worst < 0.12, worst                        # < 0.7 mm after a hand-held warp, blur and JPEG


def test_carrier_boxes_give_the_marks_alone():
    r = read(3)
    marks = {}
    for c in r["cells"]:
        assert c["status"] == "OK", c
        if c["char"] in ss.CARRIERS:
            assert [m["mark"] for m in c["marks"]] == ss.marks_of(c["char"])
            for m in c["marks"]:
                marks.setdefault(m["mark"], []).append(m)
    assert set(marks) == set(ss.MARK_NAMES)
    assert all(m["dy"] < 0 for k, ms in marks.items() if k != "dot_below" for m in ms)        # above the letter's top
    assert all(m["dy"] > 0.9 for m in marks["dot_below"])                                      # under the letter


def _bent(img: np.ndarray, mm: float = 3.0) -> np.ndarray:
    """The sheet bent like a page held in a hand: the middle rows pushed down by up to `mm`, the corners where they were
    (so the four corner squares alone no longer place the boxes, as on the owner's real photos, 2026-12-05)."""
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    push = mm * ss.PX_PER_MM * np.sin(np.pi * yy / h) * (0.6 + 0.4 * np.sin(np.pi * xx / w))
    return cv2.remap(img, xx, yy - push, cv2.INTER_LINEAR, borderValue=250)


def test_a_bent_sheet_is_read_box_by_box_and_the_strokes_stay_in_place():
    for page in (1, 3):
        flat = read(page, False)
        r = ss.read_page(_photo(_bent(_draw_page(page))), page)
        assert [c["status"] for c in r["cells"]] == ["OK"] * len(r["cells"]), [c for c in r["cells"] if c["status"] != "OK"]
        worst = max(_chamfer(_cloud(a["strokes"]), _cloud(b["strokes"])) for a, b in zip(flat["cells"], r["cells"]))
        assert worst < 0.12, worst                    # the box as found, not the layout: the strokes do not move


def test_marks_are_measured_against_the_letter_as_written():
    a = lambda y0, y1: [np.array([[1.4, y0], [1.8, y0], [1.8, y1], [1.4, y1], [1.4, y0]])]   # noqa: E731  a small "a"
    # tone in the right place but under the printed x-height line (-1), the letter written 0.45 x-height tall
    marks = ss._carrier_marks(a(-0.45, 0.0) + [np.array([[1.6, -0.62], [1.75, -0.8]])], ["acute"])
    assert [m["mark"] for m in marks] == ["acute"]
    # a dot below sitting above the baseline, under a letter written high
    marks = ss._carrier_marks(a(-0.85, -0.41) + [np.array([[1.65, -0.08], [1.7, -0.08]])], ["dot_below"])
    assert [m["mark"] for m in marks] == ["dot_below"] and marks[0]["dy"] > 0
    # a tilde wider than the letter is still the mark, and a speck far up-left is left out
    marks = ss._carrier_marks(a(-0.46, -0.11) + [np.array([[1.3, -0.8], [1.6, -1.05], [1.9, -0.8], [2.2, -1.05]]),
                                                  np.array([[0.2, -1.6], [0.21, -1.6]])], ["tilde"])
    assert [m["mark"] for m in marks] == ["tilde"]
    # a breve that touches the letter cannot be told apart
    assert ss._carrier_marks([np.array([[1.4, 0.0], [1.4, -0.5], [1.6, -0.9], [1.8, -0.5], [1.8, 0.0]])], ["breve"]) is None


def test_a_pen_dot_is_kept_where_thinning_loses_it():
    ink = np.zeros((120, 120), np.uint8)
    cv2.line(ink, (60, 30), (60, 100), 255, 5)                       # the stem of an "i"
    cv2.circle(ink, (60, 15), 3, 255, -1)                             # its dot
    stem = [np.array([[60.0, 30.0], [60.0, 100.0]])]
    dots = ss._dots(ink, stem)
    assert len(dots) == 1 and abs(dots[0][:, 0].mean() - 60) < 1 and abs(dots[0][:, 1].mean() - 15) < 1
    assert ss._dots(ink, stem + dots) == []                           # a blob a path passes through is not a dot


def test_a_page_that_cannot_be_located_or_is_another_page_is_refused():
    with pytest.raises(AppError) as e:
        ss.read_page(photo(2), 1)
    assert e.value.code == "SHEET_PAGE_MISMATCH"
    blank = cv2.imencode(".png", np.full((1200, 900), 245, np.uint8))[1].tobytes()
    with pytest.raises(AppError) as e:
        ss.read_page(blank, 1)
    assert e.value.code == "SHEET_CORNERS_NOT_FOUND"
    with pytest.raises(AppError) as e:
        ss.read_page(photo(1), 4)
    assert e.value.code == "SHEET_PAGE_INVALID"


def test_coverage_and_glyph_set_follow_the_samples_kept():
    pages = [read(1, False), read(2, False), read(3, False)]
    s = ss.summary(pages)
    assert s["coverage_pct"] == 100.0 and s["missing"] == [] and s["issues"] == []
    b_cells = [c["cell"] for p in pages for c in p["cells"] if c["char"] == "b"]
    acute = [f"{c['cell']}:acute" for p in pages for c in p["cells"] if c["char"] == "á"]
    s2 = ss.summary(pages, set(b_cells + acute))
    assert s2["missing"] == ["b", "acute"] and s2["coverage_pct"] == round(100 * 84 / 86, 2)
    gs = ss.glyph_set(pages, {b_cells[0]})
    assert gs["format"] == "ot2-glyphs/1" and len(gs["glyphs"]["b"]) == 2 and len(gs["glyphs"]["a"]) == 3
    assert len(gs["marks"]["acute"]) == 2 and "á" not in gs["glyphs"]


# ---------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def store():
    mem = InMemoryStorage()
    app.dependency_overrides[optional_storage] = lambda: mem
    yield mem
    app.dependency_overrides.pop(optional_storage, None)


def _upload(client, h, sid, page, data, store, *, as_page=None):
    r = client.post(f"{API}/styles/{sid}/pages/{as_page or page}/upload-url", headers=h,
                    json={"mime_type": "image/jpeg", "size_bytes": len(data)})
    assert r.status_code == 201, r.text
    up = r.json()
    store.put(up["upload_url"].removeprefix("memory://"), data)
    return client.post(f"{API}/styles/{sid}/pages/{as_page or page}/confirm", headers=h,
                       json={"upload_id": up["upload_id"], "mime_type": "image/jpeg"})


def _err(r) -> str:
    return r.json()["error"]["code"]


def test_a_customer_builds_a_style_from_the_sheet_and_the_manager_approves_it(client, store):
    cust, other, mgr = auth(client, "CUSTOMER"), auth(client, "CUSTOMER"), auth(client, "MANAGER")
    r = client.post(f"{API}/styles", headers=cust, json={"name": "Nét của tôi", "right_to_use_confirmed": False})
    assert r.status_code == 422 and _err(r) == "RIGHT_TO_USE_REQUIRED"
    r = client.post(f"{API}/styles", headers=cust, json={"name": "Nét của tôi", "right_to_use_confirmed": True})
    assert r.status_code == 201, r.text
    st = r.json()
    sid = st["id"]
    assert st["status"] == "DRAFT" and st["sheet_version"] == "SHEET_V1" and st["pages_total"] == 3 and st["coverage_pct"] == 0
    pdf = client.get(f"{API}/styles/sheet.pdf", headers=cust)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    assert client.get(f"{API}/styles/{sid}", headers=other).status_code == 404               # another customer's style
    r = _upload(client, cust, sid, 2, photo(2), store, as_page=1)                            # page 2 sent as page 1
    assert r.status_code == 422 and _err(r) == "SHEET_PAGE_MISMATCH"
    assert not [k for k in store.objects if k.startswith(f"styles/{sid}/")]                 # refused photo not kept
    r = _upload(client, cust, sid, 1, photo(1), store)
    assert r.status_code == 200, r.text
    assert {c["cell"]: c["status"] for c in r.json()["cells"]}[SKIP] == "EMPTY"
    r = client.post(f"{API}/styles/{sid}/submit", headers=cust)
    assert r.status_code == 422 and _err(r) == "SHEET_PAGES_MISSING" and r.json()["error"]["details"] == {"missing_pages": [2, 3]}
    first = [k for k in store.objects if k.startswith(f"styles/{sid}/p1-")]
    assert _upload(client, cust, sid, 1, photo(1, False), store).status_code == 200          # page 1 photographed again
    assert all(k not in store.objects for k in first) and _sql(
        "select count(*) from handwriting_style_pages where style_id=:s", s=sid) == 1
    assert _upload(client, cust, sid, 2, photo(2), store).status_code == 200
    assert _upload(client, cust, sid, 3, photo(3), store).status_code == 200
    d = client.get(f"{API}/styles/{sid}", headers=cust).json()
    assert d["coverage_pct"] == 100.0 and d["issues"] == [] and [p["page_no"] for p in d["pages"]] == [1, 2, 3]
    cells = client.get(f"{API}/styles/{sid}/cells", headers=cust).json()                     # the customer sees the boxes read
    assert len(cells) == 194 and all(c["strokes"] for c in cells if c["status"] == "OK")
    assert {c["page_no"] for c in cells} == {1, 2, 3} and not any(c["rejected"] for c in cells)
    assert client.get(f"{API}/styles/{sid}/cells", headers=other).status_code == 404

    r = client.post(f"{API}/styles/{sid}/submit", headers=cust)
    assert r.status_code == 200 and r.json()["status"] == "PENDING_REVIEW"
    r = client.post(f"{API}/styles/{sid}/pages/1/upload-url", headers=cust, json={"mime_type": "image/jpeg", "size_bytes": 9})
    assert r.status_code == 409 and _err(r) == "STYLE_NOT_DRAFT"

    m = client.get(f"{API}/manager/styles/{sid}", headers=mgr).json()
    assert len(m["cells"]) == 194 and all(c["strokes"] for c in m["cells"] if c["status"] == "OK")
    assert m["box"] == {"box_mm": ss.BOX, "baseline_mm": ss.BASELINE, "x_height_mm": ss.XH_MM}
    png = client.get(f"{API}/manager/styles/{sid}/cells/p1c00.png", headers=mgr)
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
    b_cells = [c["cell"] for c in m["cells"] if c["char"] == "b"]
    for cid in b_cells:
        assert client.put(f"{API}/manager/styles/{sid}/samples/{cid}", headers=mgr, json={"rejected": True}).status_code == 200
    r = client.put(f"{API}/manager/styles/{sid}/samples/p3c32:acute", headers=mgr, json={"rejected": True})
    assert r.status_code == 200 and r.json()["missing"] == ["b"] and "p3c32:acute" in r.json()["rejected_samples"]
    assert client.put(f"{API}/manager/styles/{sid}/samples/p9c99", headers=mgr, json={"rejected": True}).status_code == 404
    assert client.put(f"{API}/manager/styles/{sid}/samples/{b_cells[0]}", headers=mgr,
                      json={"rejected": False}).json()["missing"] == []

    r = client.post(f"{API}/manager/styles/{sid}/approve", headers=mgr)
    assert r.status_code == 200 and r.json()["status"] == "APPROVED", r.text
    uri = _sql("select glyph_set_uri from handwriting_styles where id=:s", s=sid)
    gs = json.loads(store.objects[uri])
    assert gs["coverage_pct"] == 100.0 and len(gs["glyphs"]["b"]) == 1 and len(gs["marks"]["acute"]) == 1
    assert sid in [s["id"] for s in client.get(f"{API}/catalog/my-styles", headers=cust).json()]

    assert client.delete(f"{API}/styles/{sid}", headers=cust).status_code == 204
    assert not [k for k in store.objects if k.startswith(f"styles/{sid}/")]
    assert client.get(f"{API}/styles/{sid}", headers=cust).status_code == 404
    assert sid not in [s["id"] for s in client.get(f"{API}/catalog/my-styles", headers=cust).json()]


def test_the_manager_rejects_with_a_reason_and_a_draft_is_not_reviewable(client, store):
    cust, mgr = auth(client, "CUSTOMER"), auth(client, "MANAGER")
    sid = client.post(f"{API}/styles", headers=cust, json={"name": "x", "right_to_use_confirmed": True}).json()["id"]
    assert client.get(f"{API}/manager/styles/{sid}", headers=mgr).status_code == 404            # still DRAFT
    assert client.post(f"{API}/manager/styles/{sid}/approve", headers=mgr).status_code == 409
    for p in (1, 2, 3):
        assert _upload(client, cust, sid, p, photo(p), store).status_code == 200
    assert client.post(f"{API}/styles/{sid}/submit", headers=cust).status_code == 200
    r = client.post(f"{API}/manager/styles/{sid}/reject", headers=mgr, json={"reason": "Chữ quá nhỏ"})
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"
    d = client.get(f"{API}/styles/{sid}", headers=cust).json()
    assert d["review_note"] == "Chữ quá nhỏ" and d["status"] == "REJECTED"


def test_sheet_photos_of_styles_not_kept_are_purged_after_the_retention_but_the_strokes_stay(client, store, monkeypatch):
    cust = auth(client, "CUSTOMER")
    keep = client.post(f"{API}/styles", headers=cust, json={"name": "k", "right_to_use_confirmed": True,
                                                             "keep_consent": True}).json()["id"]
    drop = client.post(f"{API}/styles", headers=cust, json={"name": "d", "right_to_use_confirmed": True}).json()["id"]
    for sid in (keep, drop):
        assert _upload(client, cust, sid, 1, photo(1), store).status_code == 200
    # updated_at is set by a trigger on every UPDATE, so the job's clock moves a day ahead instead
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    monkeypatch.setattr(bj, "_now", lambda: tomorrow)
    monkeypatch.setattr(bj, "PURGE_AFTER_DAYS", 0)
    from app.db.session import _factory
    with _factory()() as s:
        out = bj.photo_purge(s, order_ids=[-1], style_ids=[keep, drop], storage=store, enabled=False)   # switch off
    assert out.get("style_pages_would_delete") == 1 and out["dry_run"] is True, out
    with _factory()() as s:
        out = bj.photo_purge(s, order_ids=[-1], style_ids=[keep, drop], storage=store, enabled=True)
    assert out["style_pages_deleted"] == 1
    assert [k for k in store.objects if k.startswith(f"styles/{keep}/")] and not [
        k for k in store.objects if k.startswith(f"styles/{drop}/")]
    assert _sql("select read_result->'cells'->0->>'cell' from handwriting_style_pages where style_id=:s", s=drop) == "p1c00"
    with _factory()() as s:
        assert bj.photo_purge(s, order_ids=[-1], style_ids=[keep, drop], storage=store, enabled=True)[
            "style_pages_deleted"] == 0
    with _factory()() as s:                          # an order-scoped run (other tests) never looks at styles
        assert "style_pages_would_delete" not in bj.photo_purge(s, order_ids=[-1], storage=store, enabled=False)


# ---------------------------------------------------------------------------------------------------------------------
# a page written on the web with a pen (owner 2026-12-05)
def _drawn_mm(cell) -> list[list[list[float]]]:
    """The Hershey glyph of a box as a pen on the screen would send it: mm from the box's top-left."""
    polys = _drawn(cell.char)
    ox = _x_offset(cell, polys) - cell.x
    return [[[round(ox + x * HU, 3), round(ss.BASELINE + (y - 9) * HU, 3)] for x, y in s] for s in polys]


def _drawn_page(page: int, skip=(), overflow=()) -> list[dict]:
    out = []
    for c in (c for c in ss.layout() if c.page == page):
        if c.id in skip:
            continue
        strokes = _drawn_mm(c)
        if c.id in overflow:
            strokes = [[[x + 8.0, y] for x, y in s] for s in strokes]
        out.append({"cell": c.id, "strokes": strokes})
    return out


def test_a_page_drawn_on_the_screen_reads_like_a_photographed_one():
    r = ss.read_drawn(_drawn_page(1, skip={SKIP}, overflow={OVER}), 1)
    by = {c["cell"]: c for c in r["cells"]}
    assert r["source"] == "sheet-drawn/1" and by[SKIP]["status"] == "EMPTY" and by[OVER]["status"] == "OVERFLOW"
    flat = {c["cell"]: c for c in read(1, False)["cells"]}
    worst = 0.0
    for cid, c in by.items():
        if cid in (SKIP, OVER):
            continue
        assert c["status"] == "OK" and c["pen_width_mm"] == 0.5
        worst = max(worst, _chamfer(_cloud(c["strokes"]), _cloud(flat[cid]["strokes"])))
    assert worst < 0.12, worst                        # the same glyph, photographed or drawn: the same place and size
    marks = {c["char"]: [m["mark"] for m in c["marks"]] for c in ss.read_drawn(_drawn_page(3), 3)["cells"] if c["char"] in ss.CARRIERS}
    assert marks == {ch: ss.marks_of(ch) for ch in ss.CARRIERS}
    assert ss.read_drawn([{"cell": "p1c00", "strokes": [[[5.0, 12.0]]]}], 1)["cells"][0]["status"] == "OK"     # a tap is a dot
    for bad, code in (([{"cell": "p2c00", "strokes": []}], "CELL_NOT_FOUND"),
                      ([{"cell": "p1c00", "strokes": [[[1.0, float("nan")]]]}], "INVALID_STROKES"),
                      ([{"cell": "p1c00", "strokes": [[[1.0]]]}], "INVALID_STROKES"),
                      ([{"cell": "p1c00", "strokes": [[[1.0, 1.0]]] * 61}], "INVALID_STROKES")):
        with pytest.raises(AppError) as e:
            ss.read_drawn(bad, 1)
        assert e.value.code == code


def test_a_style_drawn_on_the_screen_goes_through_review_and_writes(client, store):
    from app.services.stroke_ai import text_to_stroke as tts
    from app.services.stroke_ai.style_source import StyleSource
    cust, mgr = auth(client, "CUSTOMER"), auth(client, "MANAGER")
    lay = client.get(f"{API}/styles/sheet-layout", headers=cust).json()
    assert lay["pages"] == 3 and lay["box_mm"] == ss.BOX and lay["baseline_mm"] == ss.BASELINE and len(lay["cells"]) == len(ss.layout())
    sid = client.post(f"{API}/styles", headers=cust, json={"name": "Vẽ trên iPad", "right_to_use_confirmed": True}).json()["id"]
    assert client.get(f"{API}/styles/{sid}/pages/1/drawn", headers=cust).json() is None
    # page 1 drawn, in two sittings: a few boxes, then the whole page
    first = _drawn_page(1)[:5]
    r = client.put(f"{API}/styles/{sid}/pages/1/drawn", headers=cust, json={"cells": first, "pen_width_mm": 0.7})
    assert r.status_code == 200, r.text
    assert sum(1 for c in r.json()["cells"] if c["status"] == "OK") == 5
    back = client.get(f"{API}/styles/{sid}/pages/1/drawn", headers=cust).json()
    assert back["pen_width_mm"] == 0.7 and [c["cell"] for c in back["cells"]] == [c["cell"] for c in first]
    r = client.put(f"{API}/styles/{sid}/pages/1/drawn", headers=cust, json={"cells": _drawn_page(1)})
    assert r.status_code == 200 and all(c["status"] == "OK" for c in r.json()["cells"])
    assert len([k for k in store.objects if k.startswith(f"styles/{sid}/p1-")]) == 1       # the first file replaced
    # page 2 photographed, page 3 drawn: the two ways mix
    assert _upload(client, cust, sid, 2, photo(2, False), store).status_code == 200
    assert client.put(f"{API}/styles/{sid}/pages/3/drawn", headers=cust, json={"cells": _drawn_page(3)}).status_code == 200
    r = client.put(f"{API}/styles/{sid}/pages/3/drawn", headers=cust, json={"cells": [{"cell": "p1c00", "strokes": []}]})
    assert r.status_code == 422 and _err(r) == "CELL_NOT_FOUND"
    st = client.get(f"{API}/styles/{sid}", headers=cust).json()
    assert st["coverage_pct"] == 100.0 and st["missing"] == []
    assert client.post(f"{API}/styles/{sid}/submit", headers=cust).json()["status"] == "PENDING_REVIEW"
    r = client.put(f"{API}/styles/{sid}/pages/1/drawn", headers=cust, json={"cells": []})
    assert r.status_code == 409 and _err(r) == "STYLE_NOT_DRAFT"
    # the Manager sees the drawn box as a picture, as a photographed one, and approves
    det = client.get(f"{API}/manager/styles/{sid}", headers=mgr).json()
    assert len(det["cells"]) == len(ss.layout()) and all(c["status"] == "OK" for c in det["cells"])
    for cid in ("p1c00", "p2c00", "p3c40"):
        img = client.get(f"{API}/manager/styles/{sid}/cells/{cid}.png", headers=mgr)
        assert img.status_code == 200 and img.content.startswith(b"\x89PNG"), cid
    assert client.get(f"{API}/manager/styles/{sid}/cells/p9c00.png", headers=mgr).status_code == 404
    assert client.post(f"{API}/manager/styles/{sid}/approve", headers=mgr).json()["status"] == "APPROVED"
    uri = _sql("select glyph_set_uri from handwriting_styles where id=:i", i=sid)
    gs = json.loads(store.objects[uri])
    assert gs["coverage_pct"] == 100.0 and len(gs["glyphs"]["a"]) == 3
    pages = tts.compose_text("Chào bạn, 2026!", paper_size="A5", font_size_mm=8, source=StyleSource(gs))
    assert len(pages) == 1 and len(pages[0].strokes) > 10


# ---- 2026-12-05: notices, writing a style again, a sentence written with it, boxes the tracer read only in part ----------
def _me(client, h) -> int:
    return client.get(f"{API}/me", headers=h).json()["id"]


def _notices(account_id: int, code: str) -> int:
    return _sql("select count(*) from notifications where account_id=:a and msg_code=:c and channel='IN_APP'", a=account_id, c=code)


def _full_style(client, cust, store, name="Bộ đủ") -> int:
    sid = client.post(f"{API}/styles", headers=cust, json={"name": name, "right_to_use_confirmed": True}).json()["id"]
    for page in (1, 2, 3):
        assert client.put(f"{API}/styles/{sid}/pages/{page}/drawn", headers=cust,
                          json={"cells": _drawn_page(page)}).status_code == 200
    return sid


def test_review_tells_the_customer_and_a_style_is_written_again_without_starting_over(client, store):
    cust, mgr = auth(client, "CUSTOMER"), auth(client, "MANAGER")
    me, mgr_id = _me(client, cust), _me(client, mgr)
    sid = _full_style(client, cust, store)
    # a sentence with the style while it is still written; letters it lacks are listed, the rest written
    r = client.post(f"{API}/styles/{sid}/preview", headers=cust, json={"text": "ban ơi ~"})
    assert r.status_code == 200, r.text
    pv = r.json()
    assert pv["strokes"] and pv["width_mm"] > 10 and pv["missing"] == ["~"]
    assert client.post(f"{API}/manager/styles/{sid}/preview", headers=mgr, json={}).status_code == 404   # still a draft

    assert client.post(f"{API}/styles/{sid}/submit", headers=cust).status_code == 200
    assert _notices(mgr_id, "STYLE_SUB") >= 1                                                     # the Manager is told
    pv = client.post(f"{API}/manager/styles/{sid}/preview", headers=mgr, json={}).json()
    assert pv["text"] and pv["strokes"]                                                           # the default sentence
    bad = next(c["cell"] for c in client.get(f"{API}/manager/styles/{sid}", headers=mgr).json()["cells"] if c["char"] == "b")
    assert client.put(f"{API}/manager/styles/{sid}/samples/{bad}", headers=mgr, json={"rejected": True}).status_code == 200
    r = client.post(f"{API}/manager/styles/{sid}/reject", headers=mgr, json={"reason": "Chữ b viết chưa rõ"})
    assert r.status_code == 200 and _notices(me, "STYLE_NO") == 1

    # turned down: back to a draft as it is, the reason and the dropped box kept
    r = client.post(f"{API}/styles/{sid}/revise", headers=cust)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["id"] == sid and d["status"] == "DRAFT" and d["review_note"] == "Chữ b viết chưa rõ" and d["rejected_samples"] == [bad]
    # the box written again is a new sample: its drop goes; the other boxes sent back unchanged keep theirs
    page = int(bad[1])
    cells = _drawn_page(page)
    for c in cells:
        if c["cell"] == bad:
            c["strokes"] = [[[x + 0.4, y] for x, y in s] for s in c["strokes"]]
    assert client.put(f"{API}/styles/{sid}/pages/{page}/drawn", headers=cust, json={"cells": cells}).status_code == 200
    assert client.get(f"{API}/styles/{sid}", headers=cust).json()["rejected_samples"] == []

    assert client.post(f"{API}/styles/{sid}/submit", headers=cust).status_code == 200
    assert client.post(f"{API}/manager/styles/{sid}/approve", headers=mgr).status_code == 200
    assert _notices(me, "STYLE_OK") == 1
    # approved: it stays approved, a draft copy is made with its pages (files copied, not shared)
    r = client.post(f"{API}/styles/{sid}/revise", headers=cust)
    assert r.status_code == 201, r.text
    cp = r.json()
    assert cp["id"] != sid and cp["status"] == "DRAFT" and cp["name"].endswith("(bản sửa)") and cp["coverage_pct"] == 100.0
    assert client.get(f"{API}/styles/{sid}", headers=cust).json()["status"] == "APPROVED"
    files = lambda i: {k for k in store.objects if k.startswith(f"styles/{i}/p")}          # noqa: E731
    assert len(files(cp["id"])) == 3 and not files(cp["id"]) & files(sid)
    assert client.post(f"{API}/styles/{cp['id']}/revise", headers=cust).status_code == 409         # a draft is written as is
    assert client.delete(f"{API}/styles/{cp['id']}", headers=cust).status_code == 204
    assert len(files(sid)) == 3                                                                     # the original untouched


def test_writing_one_box_of_a_photographed_page_again_keeps_the_photo(client, store):
    cust, mgr = auth(client, "CUSTOMER"), auth(client, "MANAGER")
    sid = client.post(f"{API}/styles", headers=cust, json={"name": "Ảnh rồi sửa", "right_to_use_confirmed": True}).json()["id"]
    assert _upload(client, cust, sid, 1, photo(1), store).status_code == 200
    shot = next(k for k in store.objects if k.startswith(f"styles/{sid}/p1-") and k.endswith(".jpg"))
    read = {c["cell"]: c for c in client.get(f"{API}/styles/{sid}/cells", headers=cust).json()}
    # the FE sends the boxes read in the photo (in mm, marked traced) and the one written again on the screen
    mm = lambda strokes: [[[x * ss.XH_MM, y * ss.XH_MM + ss.BASELINE] for x, y in s] for s in strokes]   # noqa: E731
    cells = [{"cell": k, "strokes": mm(c["strokes"]), "traced": True} for k, c in read.items() if c["strokes"]]
    cells.append({"cell": SKIP, "strokes": _drawn_mm(next(c for c in ss.layout() if c.id == SKIP))})
    r = client.put(f"{API}/styles/{sid}/pages/1/drawn", headers=cust, json={"cells": cells})
    assert r.status_code == 200, r.text
    assert {c["cell"]: c["status"] for c in r.json()["cells"]}[SKIP] == "OK"
    assert shot in store.objects                                                         # the photo is not thrown away
    back = client.get(f"{API}/styles/{sid}/pages/1/drawn", headers=cust).json()
    assert sum(1 for c in back["cells"] if c.get("traced")) == len(cells) - 1
    page = _sql("select read_result from handwriting_style_pages where style_id=:s", s=sid)
    by = {c["cell"]: c for c in page["cells"]}
    assert page["photo"]["path"] == shot and by[SKIP]["ordered"] is True and by["p1c00"]["ordered"] is False
    for p in (2, 3):
        assert client.put(f"{API}/styles/{sid}/pages/{p}/drawn", headers=cust, json={"cells": _drawn_page(p)}).status_code == 200
    assert client.post(f"{API}/styles/{sid}/submit", headers=cust).status_code == 200
    png = client.get(f"{API}/manager/styles/{sid}/cells/p1c00.png", headers=mgr)                  # a carried-over box: its photo
    assert png.status_code == 200 and png.content == ss.cell_png(store.objects[shot], 1, "p1c00")
    assert client.delete(f"{API}/styles/{sid}", headers=cust).status_code == 204
    assert shot not in store.objects


def test_a_piece_of_ink_no_traced_stroke_covers_is_measured():
    ink = np.zeros((200, 200), np.uint8)
    cv2.line(ink, (20, 100), (180, 100), 255, 5)                        # a 16 mm stroke at 10 px / mm
    whole = [np.array([[20.0, 100.0], [180.0, 100.0]])]
    half = [np.array([[20.0, 100.0], [100.0, 100.0]])]
    assert ss._missed_mm(ink, whole, 5, ss.PX_PER_MM) == 0.0
    assert 7.0 < ss._missed_mm(ink, half, 5, ss.PX_PER_MM) < 8.5 > ss.MISSED_MAX_MM


def test_a_letter_the_tracer_reads_in_part_is_not_ok():
    """The Hershey "K" (the leg starts from the middle of the arm) loses its arm in the shared tracer: the box is INCOMPLETE,
    not a usable sample that writes orders without it."""
    g = HersheySource("futural").char("K")
    real = HAND_K.pop("K")
    HAND_K["K"] = g.base
    try:
        r = ss.read_page(_photo(_draw_page(2)), 2)
    finally:
        HAND_K["K"] = real
    ks = [c for c in r["cells"] if c["char"] == "K"]
    assert ks and all(c["status"] == "INCOMPLETE" and c["missed_mm"] > ss.MISSED_MAX_MM for c in ks)
    assert all(c["status"] == "OK" for c in r["cells"] if c["char"] != "K")


# ---- 2026-12-05: a box written for the character next to it (the writer slipped a box) -----------------------------------
def _hand_page(page: int, slip: dict[str, str] | None = None, seed: int = 7) -> list[dict]:
    """A page as a hand writes it: every box its letter a little different (size, slant, wobble); `slip` {box: the
    character actually written in it}."""
    rng = np.random.default_rng(seed + page)
    out = []
    for c in (c for c in ss.layout() if c.page == page):
        polys = _drawn((slip or {}).get(c.id, c.char))
        sx, sy, shear = rng.uniform(0.94, 1.06), rng.uniform(0.94, 1.06), rng.uniform(-0.06, 0.06)
        ox = _x_offset(c, polys) - c.x
        strokes = []
        for s in polys:
            pts = []
            for x, y in s:
                y2 = (y - 9) * sy
                pts.append([round(ox + (x * sx - y2 * shear) * HU + rng.normal(0, 0.06), 3),
                            round(ss.BASELINE + y2 * HU + rng.normal(0, 0.06), 3)])
            strokes.append(pts)
        out.append({"cell": c.id, "strokes": strokes})
    return out


def _box_of(ch: str, k: int = 0) -> str:
    return [c.id for c in ss.layout() if c.char == ch][k]


SLIP = {_box_of("B"): "A", _box_of("C", 0): "B", _box_of("C", 1): "B"}     # "A" three times, "B" three times (style 580)


def test_boxes_written_for_the_next_character_are_flagged_and_nothing_else():
    clean = [ss.read_drawn(_hand_page(p), p) for p in (1, 2, 3)]
    assert ss.misplaced(clean) == {}
    slipped = [ss.read_drawn(_hand_page(p, SLIP), p) for p in (1, 2, 3)]
    assert ss.misplaced(slipped) == {_box_of("B"): "A", _box_of("C", 0): "B", _box_of("C", 1): "B"}
    # a box the Manager dropped is not judged; one hand all alike (no spread to measure) is not judged either
    assert _box_of("B") not in ss.misplaced(slipped, {_box_of("B")})
    assert ss.misplaced([ss.read_drawn(_drawn_page(p), p) for p in (1, 2, 3)]) == {}


def test_a_slipped_box_is_reported_the_moment_it_is_left():
    """Owner 2026-12-07 ("the feature does not work"): on the web pad the page is checked every time a box is left, so the
    check must speak from the first letters (MIN_PAIRS was 10: nothing before the 11th box). Page 1 written box by box."""
    order = [c.id for c in ss.layout() if c.page == 1]
    so_far = lambda cells, k: [{"page_no": 1, "cells": [c for c in cells if c["cell"] in order[:k]]}]   # noqa: E731
    slip = {_box_of("b"): "a"}                                                 # the first "b" box (box 4) holds an "a"
    cells = ss.read_drawn(_hand_page(1, slip), 1)["cells"]
    assert ss.misplaced(so_far(cells, 3)) == {}                               # a, a, a: nothing to judge yet
    assert ss.misplaced(so_far(cells, 4)) == slip                             # the slipped box, as soon as it is written
    # a box written for the letter AFTER it is judged once that letter's first box exists (before, the writer has no "d")
    ahead = {_box_of("c", 0): "d"}
    cells = ss.read_drawn(_hand_page(1, ahead), 1)["cells"]
    assert ss.misplaced(so_far(cells, 9)) == {}
    assert ss.misplaced(so_far(cells, 10)) == ahead
    # a clean page raises no warning anywhere along the way
    clean = ss.read_drawn(_hand_page(1), 1)["cells"]
    assert all(ss.misplaced(so_far(clean, k)) == {} for k in range(1, len(order) + 1))


def test_a_slip_that_runs_on_is_flagged_all_along():
    # style 618: "A" in both "B" boxes, so "B" in both "C" boxes and no box holds a "B" of the writer's to compare with
    chain = {_box_of("B", 0): "A", _box_of("B", 1): "A", _box_of("C", 0): "B", _box_of("C", 1): "B"}
    assert ss.misplaced([ss.read_drawn(_hand_page(p, chain), p) for p in (1, 2, 3)]) == chain


def test_the_customer_is_warned_of_a_slipped_box_and_may_still_submit(client, store):
    cust, mgr = auth(client, "CUSTOMER"), auth(client, "MANAGER")
    sid = client.post(f"{API}/styles", headers=cust, json={"name": "Lệch ô", "right_to_use_confirmed": True}).json()["id"]
    for page in (1, 2, 3):
        assert client.put(f"{API}/styles/{sid}/pages/{page}/drawn", headers=cust,
                          json={"cells": _hand_page(page, SLIP)}).status_code == 200
    st = client.get(f"{API}/styles/{sid}", headers=cust).json()
    assert {(s["cell"], s["char"], s["like"]) for s in st["suspects"]} == {
        (_box_of("B"), "B", "A"), (_box_of("C", 0), "C", "B"), (_box_of("C", 1), "C", "B")}
    cells = {c["cell"]: c for c in client.get(f"{API}/styles/{sid}/cells", headers=cust).json()}
    assert cells[_box_of("C", 0)]["like"] == "B" and cells[_box_of("C", 0)]["status"] == "OK"
    assert cells[_box_of("D", 0)]["like"] is None
    # written again where it belongs: the warning goes
    fixed = [b for b in _hand_page(2) if b["cell"] in SLIP]
    rest = [b for b in _hand_page(2, SLIP) if b["cell"] not in SLIP]
    assert client.put(f"{API}/styles/{sid}/pages/2/drawn", headers=cust, json={"cells": rest + fixed}).status_code == 200
    assert client.get(f"{API}/styles/{sid}", headers=cust).json()["suspects"] == []
    # a warning never blocks: slipped again, it is still sent, and the Manager sees the same boxes
    assert client.put(f"{API}/styles/{sid}/pages/2/drawn", headers=cust,
                      json={"cells": _hand_page(2, SLIP)}).status_code == 200
    assert client.post(f"{API}/styles/{sid}/submit", headers=cust).json()["status"] == "PENDING_REVIEW"
    det = client.get(f"{API}/manager/styles/{sid}", headers=mgr).json()
    assert len(det["suspects"]) == 3 and next(c for c in det["cells"] if c["cell"] == _box_of("B"))["like"] == "A"


def test_the_customer_may_say_a_flagged_box_is_written_right_and_the_manager_sees_it(client, store):
    cust, mgr = auth(client, "CUSTOMER"), auth(client, "MANAGER")
    sid = client.post(f"{API}/styles", headers=cust, json={"name": "Xác nhận", "right_to_use_confirmed": True}).json()["id"]
    for page in (1, 2, 3):
        assert client.put(f"{API}/styles/{sid}/pages/{page}/drawn", headers=cust,
                          json={"cells": _hand_page(page, SLIP)}).status_code == 200
    box = _box_of("C", 0)
    r = client.post(f"{API}/styles/{sid}/cells/{_box_of('D', 0)}/confirm", headers=cust)
    assert r.status_code == 422 and _err(r) == "CELL_NOT_FLAGGED"
    r = client.post(f"{API}/styles/{sid}/cells/{box}/confirm", headers=cust)
    assert r.status_code == 200, r.text
    marks = {s["cell"]: s["confirmed"] for s in r.json()["suspects"]}
    assert marks[box] is True and marks[_box_of("C", 1)] is False
    # the page sent again unchanged keeps the confirmation; the box written again loses it
    assert client.put(f"{API}/styles/{sid}/pages/2/drawn", headers=cust, json={"cells": _hand_page(2, SLIP)}).status_code == 200
    assert {s["cell"]: s["confirmed"] for s in client.get(f"{API}/styles/{sid}", headers=cust).json()["suspects"]}[box] is True
    again = [dict(b, strokes=[[[x + 0.3, y] for x, y in st] for st in b["strokes"]]) if b["cell"] == box else b
             for b in _hand_page(2, SLIP)]
    assert client.put(f"{API}/styles/{sid}/pages/2/drawn", headers=cust, json={"cells": again}).status_code == 200
    st = client.get(f"{API}/styles/{sid}", headers=cust).json()
    assert not any(s["confirmed"] for s in st["suspects"] if s["cell"] == box)
    assert client.post(f"{API}/styles/{sid}/cells/{box}/confirm", headers=cust).status_code == 200
    # the Manager sees the flag and the customer's word on it; a style under review takes no confirmation
    assert client.post(f"{API}/styles/{sid}/submit", headers=cust).json()["status"] == "PENDING_REVIEW"
    det = client.get(f"{API}/manager/styles/{sid}", headers=mgr).json()
    assert next(c for c in det["cells"] if c["cell"] == box)["writer_confirmed"] is True
    assert client.post(f"{API}/styles/{sid}/cells/{box}/confirm", headers=cust).status_code == 409
