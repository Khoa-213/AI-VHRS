"""The order's own paper in the sketch (owner request 2026-11-30, migration 0039).

A sketch was always black-ish ink on near-white paper, whatever paper the customer chose. Checked here:
  * the layout follows the printed sheet: its decoration widens the margins, and on a ruled sheet every baseline stands on
    a printed line (plain and styled text, any vertical placement). Without a grid the layout is what it was;
  * the picture is drawn on the sheet's flat picture or colour, a transparent ink darkens the paper, the line follows the pen;
  * the Manager stores a sheet picture, the catalogue tells the web app about it, and the template preview draws on it.
The media bucket is an in-memory double. Everything created carries a 'pytest_' code and is removed by conftest.
"""
import cv2
import numpy as np
import pytest

from app.domain import text_layout
from app.domain.text_layout import Margins, PaperGrid
from app.integrations.storage import InMemoryStorage, optional_media_storage
from app.main import app
from app.services import paper_look
from app.services.stroke_ai import render_image as ri
from app.services.stroke_ai import styled_text
from app.services.stroke_ai import text_to_stroke as tts
from app.services.stroke_ai.trajectory import Page, Stroke
from tests.test_api_manager_ops import M, _paper, mgr  # noqa: F401
from tests.test_api_orders import API
from tests.test_api_workshop import _err, _user  # noqa: F401

RULED = PaperGrid(safe=Margins(5, 14, 18, 22), line_pitch_mm=8.0, first_line_mm=33.0)
TEXT = "LLL LL L\nLLLL L\nLL LLL"                 # one stroke each, ending on the baseline: its lowest ink is the baseline


@pytest.fixture
def bucket(monkeypatch):
    mem = InMemoryStorage()
    app.dependency_overrides[optional_media_storage] = lambda: mem
    monkeypatch.setattr(paper_look, "_read_media", mem.read)       # where the sketch reads a sheet picture from
    paper_look.forget_faces()
    yield mem
    app.dependency_overrides.pop(optional_media_storage, None)
    paper_look.forget_faces()


def _baselines(page: Page) -> list[float]:
    return sorted({round(max(y for _, y in s.points), 3) for s in page.strokes})


def _on_lines(ys: list[float], grid: PaperGrid) -> bool:
    return all(abs(((y - grid.first_line_mm) / grid.line_pitch_mm) - round((y - grid.first_line_mm) / grid.line_pitch_mm)) < 1e-3
               for y in ys)


# ---------------------------------------------------------------------------------------------- the layout on a printed sheet
def test_the_grid_puts_things_on_printed_lines():
    assert RULED.on_line(33.0) == 33.0 and RULED.on_line(33.1) == 41.0 and RULED.on_line(10.0) == 33.0
    assert RULED.pitch(7.9) == 8.0 and RULED.pitch(8.0) == 8.0 and RULED.pitch(8.4) == 16.0
    assert RULED.whole_lines(19.9) == 16.0 and RULED.whole_lines(-19.9) == -16.0 and RULED.whole_lines(3.0) == 0.0
    assert RULED.margins(Margins(15, 15, 15, 15)) == Margins(15, 15, 18, 22)      # the larger of the two, side by side
    plain = PaperGrid(safe=Margins(20, 20, 20, 20))
    assert not plain.ruled and plain.on_line(12.3) == 12.3 and plain.pitch(7.0) == 7.0 and plain.whole_lines(3.3) == 3.3
    assert RULED.to_json() == {"safe_margins_mm": {"top": 5, "bottom": 14, "left": 18, "right": 22},
                               "line_pitch_mm": 8.0, "first_line_mm": 33.0}


def test_without_a_grid_the_layout_is_what_it_was():
    page = tts.compose_text(TEXT, font_name="futural", paper_size="A5", font_size_mm=4.2, alignment="LEFT", variation=0)[0]
    ys = _baselines(page)
    first = 15.0 + (tts.CAP_UNITS + tts.HEADROOM_UNITS) * 4.2 / tts.CAP_UNITS       # top margin + the line's ascent
    assert ys == pytest.approx([first + i * 1.9 * 4.2 for i in range(3)], abs=1e-3)
    assert min(x for s in page.strokes for x, _ in s.points) >= 15.0


@pytest.mark.parametrize("valign", ["TOP", "MIDDLE", "BOTTOM"])
def test_plain_text_stands_on_the_printed_lines_and_keeps_out_of_the_decoration(valign):
    page = tts.compose_text(TEXT, font_name="futural", paper_size="A5", font_size_mm=4.2, alignment="LEFT", variation=0,
                            vertical_align=valign, grid=RULED)[0]
    ys = _baselines(page)
    assert len(ys) == 3 and _on_lines(ys, RULED)
    assert ys[1] - ys[0] == pytest.approx(8.0) and ys[2] - ys[1] == pytest.approx(8.0)       # 4.2 mm letters: every line
    xs = [x for s in page.strokes for x, _ in s.points]
    assert min(xs) >= 18.0 - 1e-6 and max(xs) <= 148.0 - 22.0 + 1e-6                            # the sheet's own margins
    assert max(ys) <= 210.0 - 14.0
    if valign == "TOP":
        assert ys[0] == 33.0                                    # the first printed line that leaves room for the letters
    # letters too tall for one ruled line take every second one
    tall = _baselines(tts.compose_text(TEXT, font_name="futural", paper_size="A5", font_size_mm=6.0, alignment="LEFT",
                                       variation=0, grid=RULED)[0])
    assert _on_lines(tall, RULED) and tall[1] - tall[0] == pytest.approx(16.0)


def test_styled_text_of_mixed_sizes_stands_on_the_printed_lines_too():
    layout = text_layout.parse({"spans": [{"start": 0, "end": 8, "size_mm": 7.0}], "line_spacing": 1.0}, TEXT)
    page = styled_text.compose_styled(TEXT, layout, font_name="futural", paper_size="A5", font_size_mm=4.2, alignment="LEFT",
                                      variation=0, grid=RULED)[0]
    ys = _baselines(page)
    assert len(ys) == 3 and _on_lines(ys, RULED)
    assert ys[1] - ys[0] >= 8.0 - 1e-6 and ys[2] - ys[1] == pytest.approx(8.0)       # the lines never run into each other
    assert min(x for s in page.strokes for x, _ in s.points) >= 18.0 - 1e-6
    free = styled_text.compose_styled(TEXT, layout, font_name="futural", paper_size="A5", font_size_mm=4.2, alignment="LEFT",
                                      variation=0)[0]
    assert not _on_lines(_baselines(free), RULED)               # and without a grid nothing is moved


def test_the_engine_records_which_printed_sheet_the_layout_followed():
    from app.services.stroke_ai import engine
    made = engine.generate_ot3("Xin chào", None, font_uri="hershey:futural", font_size_mm=4.2, alignment="LEFT", paper_size="A5",
                               seed=None, v_max_mm_s=30.0, pen_category="GEL", chars=8, grid=RULED)
    assert made.engine["paper_grid"] == RULED.to_json()
    assert made.engine["margins_mm"] == {"top": 15.0, "bottom": 15.0, "left": 18.0, "right": 22.0}
    free = engine.generate_ot3("Xin chào", None, font_uri="hershey:futural", font_size_mm=4.2, alignment="LEFT", paper_size="A5",
                               seed=None, v_max_mm_s=30.0, pen_category="GEL", chars=8)
    assert "paper_grid" not in free.engine and free.engine["margins_mm"]["left"] == 15.0


# ---------------------------------------------------------------------------------------------- the picture
def _line_page() -> Page:
    page = Page("A6")
    page.strokes.append(Stroke([(20.0, 40.0), (85.0, 40.0)], "base", 0))
    return page


def test_the_sheet_is_the_papers_colour_or_its_picture_and_the_ink_darkens_it():
    page = _line_page()
    white = ri.render(page, ink_hex="#1F3A93", stroke_width_mm=1.0)
    assert tuple(white[5, 5]) == ri.PAPER_BGR["PLAIN"]                       # no paper known: as before
    orange = ri.render(page, ink_hex="#1F3A93", stroke_width_mm=1.0, look=ri.PaperLook(tone=ri.tone_bgr("#FFAA66")))
    assert tuple(orange[5, 5]) == (0x66, 0xAA, 0xFF)                          # BGR of the paper's colour
    on_white, on_orange = white[200, 250].astype(int), orange[200, 250].astype(int)       # the middle of the line
    assert (on_orange <= on_white + 2).all() and on_orange[0] < on_white[0] - 40    # the same blue ink is darker on orange paper
    assert (on_orange <= np.array([0x66, 0xAA, 0xFF])).all()                  # ink only ever darkens the sheet
    covered = ri.render(page, ink_hex="#FFFFFF", stroke_width_mm=1.0, look=ri.PaperLook(tone=ri.tone_bgr("#333333")),
                        pen_category="GEL", opaque_ink=True)
    assert tuple(covered[200, 250]) == (255, 255, 255)                        # an opaque ink hides the paper
    lost = ri.render(page, ink_hex="#FFFFFF", stroke_width_mm=1.0, look=ri.PaperLook(tone=ri.tone_bgr("#333333")), pen_category="GEL")
    assert tuple(lost[200, 250]) == (0x33, 0x33, 0x33)                        # a transparent white ink cannot be seen on it

    face = np.zeros((420, 300, 3), np.uint8)
    face[:, :150], face[:, 150:] = (10, 200, 10), (200, 10, 10)               # left half green, right half blue
    drawn = ri.render(page, ink_hex="#000000", stroke_width_mm=1.0, look=ri.PaperLook(face=face, tone=ri.tone_bgr("#FFAA66")))
    assert drawn.shape[:2] == (740, 525)                                      # A6 at 5 px/mm, whatever the picture's size
    assert tuple(drawn[20, 20]) == (10, 200, 10) and tuple(drawn[20, 500]) == (200, 10, 10)   # the picture wins over the colour
    wide = ri.render(page, look=ri.PaperLook(face=np.concatenate([face, face], axis=1)))   # a picture twice too wide
    assert tuple(wide[20, 20]) == (200, 10, 10) and tuple(wide[20, 500]) == (10, 200, 10)   # is cropped evenly, never squeezed


def test_the_line_follows_the_pen():
    page = _line_page()

    def ink_rows(img, x):                                                     # how many rows of column x hold ink
        return int((img[:, x].astype(int).sum(axis=1) < 600).sum())
    gel = ri.render(page, ink_hex="#000000", stroke_width_mm=1.0, pen_category="GEL")
    ball = ri.render(page, ink_hex="#000000", stroke_width_mm=1.0, pen_category="BALLPOINT")
    assert gel[200, 250].astype(int).sum() < ball[200, 250].astype(int).sum()                  # a ballpoint writes greyer
    brush = ri.render(page, ink_hex="#000000", stroke_width_mm=2.0, pen_category="BRUSH")
    assert ink_rows(brush, 105) < ink_rows(brush, 260) and ink_rows(brush, 420) < ink_rows(brush, 260)   # thin where it lands and lifts
    even = ri.render(page, ink_hex="#000000", stroke_width_mm=2.0, pen_category="GEL")
    assert ink_rows(even, 105) == ink_rows(even, 260)
    # measured values of a material profile replace the pen's illustration values
    pale = ri.render(page, ink_hex="#000000", stroke_width_mm=1.0, pen_category="GEL", darkness=0.4)
    assert pale[200, 250].astype(int).sum() > gel[200, 250].astype(int).sum() + 200
    bled = ri.render(page, ink_hex="#000000", stroke_width_mm=1.0, pen_category="GEL", bleed_mm=0.6)
    assert ink_rows(ri.render(page, ink_hex="#000000", stroke_width_mm=1.0, pen_category="GEL"), 250) <= ink_rows(bled, 250)
    assert bled[194, 250].astype(int).sum() < gel[194, 250].astype(int).sum()                    # ink beyond the line's own edge


def test_render_arguments_come_from_the_rows_and_a_measured_profile_wins():
    class Row:
        def __init__(self, **kw):
            self.__dict__.update(kw)
    paper = Row(surface="PLAIN", specs={"tone_hex": {"value": "#FFAA66", "source": "ASSUMED"}}, face_path=None)
    pen = Row(category="FOUNTAIN", stroke_width_mm=0.6)
    ink = Row(hex_code="#1B2A49", specs={"opacity": {"value": "OPAQUE", "source": "SUPPLIER"}})
    args = paper_look.render_args(paper, pen, ink)
    assert args["pen_category"] == "FOUNTAIN" and args["stroke_width_mm"] == 0.6 and args["ink_hex"] == "#1B2A49"
    assert args["look"].tone == (0x66, 0xAA, 0xFF) and args["look"].face is None and args["opaque_ink"] is True
    assert args["darkness"] is None and args["bleed_mm"] is None
    measured = paper_look.render_args(paper, pen, ink, Row(line_width_mm=0.72, darkness=0.8, bleed_mm=0.1))
    assert (measured["stroke_width_mm"], measured["darkness"], measured["bleed_mm"]) == (0.72, 0.8, 0.1)
    assert paper_look.render_args(None, None, None)["look"] is None                # nothing chosen yet: the old picture
    assert paper_look.grid_of(paper) is None and paper_look.writing(paper) is None    # a coloured sheet prints no lines
    ruled = Row(specs={"line_pitch_mm": {"value": 9.83, "source": "ASSUMED"}, "first_line_mm": {"value": 43.8, "source": "ASSUMED"}})
    size = paper_look.writing(ruled)["font_size_every_line_mm"]
    assert size == 5.1                                          # 9.83 / 1.9 = 5.17: rounded down, or the promise breaks
    page = tts.compose_text(TEXT, font_name="futural", paper_size="A5", font_size_mm=size, variation=0, grid=paper_look.grid_of(ruled))[0]
    ys = _baselines(page)
    assert ys[1] - ys[0] == pytest.approx(9.83, abs=1e-3)       # every printed line, as the name says


# ---------------------------------------------------------------------------------------------- the catalogue
def _sheet_png(w=592, h=840, colour=(180, 200, 230)) -> bytes:
    img = np.full((h, w, 3), colour, np.uint8)
    img[:40] = (20, 20, 200)                                                    # a printed band along the top edge
    return cv2.imencode(".png", img)[1].tobytes()


SPECS = {"tone_hex": {"value": "#e6c8b4", "source": "ASSUMED"},
         "line_pitch_mm": {"value": 8.0, "source": "MEASURED"}, "first_line_mm": {"value": 33.0, "source": "MEASURED"},
         "margin_left_mm": {"value": 18, "source": "MEASURED"}, "margin_bottom_mm": {"value": 14, "source": "ASSUMED"}}


def test_the_manager_stores_a_sheet_picture_and_the_catalogue_tells_the_web_app(client, mgr, bucket):
    paper = _paper(client, mgr, size="A5")
    assert (paper["face_url"], paper["tone_hex"], paper["writing"]) == (None, None, None)
    url = f"{M}/papers/{paper['id']}/face"
    head = {**mgr, "Content-Type": "image/png"}
    side = client.put(url, headers=head, content=_sheet_png(840, 592))          # a sheet lying on its side
    assert side.status_code == 422 and _err(side) == "FACE_WRONG_SHAPE" and side.json()["error"]["details"]["paper_size"] == "A5"
    assert client.put(url, headers=head, content=_sheet_png(600, 600)).status_code == 422       # a square: part of a sheet
    assert client.put(url, headers={**_user(client, "STAFF")[0], "Content-Type": "image/png"}, content=_sheet_png()).status_code == 403

    r = client.put(url, headers=head, content=_sheet_png())
    assert r.status_code == 200 and "/face-" in r.json()["face_url"] and r.json()["image_url"] is None     # not the product photo
    stored = [p for p in bucket.objects if p.startswith(f"papers/{paper['id']}/face-")]
    assert len(stored) == 1 and stored[0].endswith(".webp")
    r = client.put(f"{M}/papers/{paper['id']}/specs", headers=mgr, json={"specs": SPECS})
    assert r.status_code == 200 and r.json()["tone_hex"] == "#E6C8B4"
    assert r.json()["writing"] == {"safe_margins_mm": {"top": 5.0, "bottom": 14.0, "left": 18.0, "right": 5.0},
                                   "line_pitch_mm": 8.0, "first_line_mm": 33.0, "font_size_every_line_mm": 4.2}
    bad = client.put(f"{M}/papers/{paper['id']}/specs", headers=mgr, json={"specs": {"line_pitch_mm": {"value": 1, "source": "MEASURED"}}})
    assert bad.status_code == 422                                               # a ruling of 1 mm is not a ruling

    client.put(f"{M}/papers/{paper['id']}/specs", headers=mgr, json={"specs": SPECS})
    shown = next(p for p in client.get(f"{API}/catalog/papers").json() if p["id"] == paper["id"])      # what a customer's page reads
    assert shown["face_url"] == r.json()["face_url"] and shown["tone_hex"] == "#E6C8B4" and shown["writing"]["line_pitch_mm"] == 8.0

    gone = client.delete(url, headers=mgr)
    assert gone.status_code == 200 and gone.json()["face_url"] is None and gone.json()["tone_hex"] == "#E6C8B4"
    assert not [p for p in bucket.objects if p.startswith(f"papers/{paper['id']}/face-")]
    assert client.delete(url, headers=mgr).status_code == 200                   # asked twice: nothing more to do


def _template_id(client) -> int:
    # the single-line upright Hershey template: HERSHEY_SIMPLEX, TPL-001 since migration 0043
    from app.domain.catalog_codes import current
    return next(t["id"] for t in client.get(f"{API}/catalog/templates").json() if current(t["code"]) == "TPL-001")


def test_the_template_preview_is_drawn_on_the_chosen_paper_with_its_lines(client, mgr, bucket):
    paper = _paper(client, mgr, size="A6")
    tpl = _template_id(client)
    body = {"text": "LLL", "font_size_mm": 4.2, "alignment": "LEFT", "paper_size": "A5", "layout": {"vertical_align": "TOP"}}

    def png(extra):
        r = client.post(f"{API}/catalog/templates/{tpl}/preview", json={**body, **extra})
        assert r.status_code == 200 and r.headers["content-type"] == "image/png", r.text
        return cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)

    plain = png({})
    assert plain.shape[:2] == (840, 592) and tuple(plain[3, 3]) == (255, 255, 255)        # as before: A5, white, margin frame
    client.put(f"{M}/papers/{paper['id']}/specs", headers=mgr, json={"specs": SPECS})
    tinted = png({"paper_type_id": paper["id"]})
    assert tinted.shape[:2] == (740, 525)                                       # the paper's own size (A6), not `paper_size`
    assert tuple(tinted[3, 3]) == (0xB4, 0xC8, 0xE6)                            # the paper's colour, no frame drawn on it
    ink = np.where(tinted.astype(int).sum(axis=2) < 300)                        # the dark ink of "LLL"
    assert ink[0].max() == pytest.approx(33.0 * 5, abs=3) and ink[1].min() >= 18.0 * 5 - 3     # on the first printed line, inside the margin

    client.put(f"{M}/papers/{paper['id']}/face", headers={**mgr, "Content-Type": "image/png"}, content=_sheet_png(525, 740))
    faced = png({"paper_type_id": paper["id"]})
    assert tuple(faced[10, 10]) != (0xB4, 0xC8, 0xE6) and faced[10, 10][2] > 150 and faced[10, 10][0] < 60    # the printed red band
    assert abs(int(faced[400, 20][0]) - 180) < 12 and abs(int(faced[400, 20][2]) - 230) < 12                  # the sheet's picture below it

    r = client.post(f"{API}/catalog/templates/{tpl}/preview", json={**body, "paper_type_id": 2_000_000_000})
    assert r.status_code == 404 and _err(r) == "MATERIAL_NOT_FOUND"


# ---------------------------------------------------------------------------------------------- a new paper needs one upload
def _ruled_sheet(pitch_mm=8.0, first_mm=30.0, lines=20, colour=(205, 228, 240), left_mm=12.0, right_mm=10.0) -> bytes:
    """An A5 letter sheet at 5 px/mm: cream paper, thin grey printed lines."""
    img = np.full((1050, 740, 3), colour, np.uint8)
    for i in range(lines):
        y = int(round((first_mm + i * pitch_mm) * 5))
        img[y:y + 2, int(left_mm * 5):740 - int(right_mm * 5)] = (150, 160, 165)
    return cv2.imencode(".png", img)[1].tobytes()


def test_uploading_the_sheet_picture_of_a_new_paper_is_all_it_takes(client, mgr, bucket):
    """The owner's question (2026-11-30): a paper added later must appear in the sketch too. The picture is read for the
    sheet's colour and its printed lines; what it says is an estimate and never replaces a value somebody entered."""
    paper = _paper(client, mgr, size="A5")
    head = {**mgr, "Content-Type": "image/png"}
    r = client.put(f"{M}/papers/{paper['id']}/face", headers=head, content=_ruled_sheet())
    assert r.status_code == 200, r.text
    specs = r.json()["specs"]
    assert {k: v["source"] for k, v in specs.items()} == dict.fromkeys(specs, "ASSUMED")       # estimates, and they say so
    assert all("chưa đo" in v["note"] for v in specs.values())
    assert specs["line_pitch_mm"]["value"] == pytest.approx(8.0, abs=0.05) and specs["first_line_mm"]["value"] == pytest.approx(30.0, abs=0.4)
    assert specs["margin_left_mm"]["value"] == pytest.approx(12.0, abs=0.6) and specs["margin_right_mm"]["value"] == pytest.approx(10.0, abs=0.6)
    assert r.json()["tone_hex"] == specs["tone_hex"]["value"]
    blue, green, red = (int(r.json()["tone_hex"][i:i + 2], 16) for i in (5, 3, 1))
    assert abs(blue - 205) < 8 and abs(green - 228) < 8 and abs(red - 240) < 8                 # the paper, not its lines
    assert r.json()["writing"]["line_pitch_mm"] == specs["line_pitch_mm"]["value"] and r.json()["writing"]["font_size_every_line_mm"] == 4.2

    # ... and a sketch on this paper is drawn on the picture with the text on its printed lines
    tpl = _template_id(client)
    png = client.post(f"{API}/catalog/templates/{tpl}/preview", json={
        "text": "LLL", "font_size_mm": 4.2, "alignment": "LEFT", "layout": {"vertical_align": "TOP"}, "paper_type_id": paper["id"]})
    img = cv2.imdecode(np.frombuffer(png.content, np.uint8), cv2.IMREAD_COLOR)
    dark = np.where(img.astype(int).sum(axis=2) < 200)                                          # the black ink only
    assert dark[0].max() == pytest.approx(specs["first_line_mm"]["value"] * 5, abs=4)          # on the first printed line
    assert abs(int(img[5, 5][0]) - 205) < 12                                                    # the sheet picture is the background

    # a value somebody measured stays; the estimates follow the next picture
    measured = {**specs, "line_pitch_mm": {"value": 8.2, "source": "MEASURED"},
                "tone_hex": {"value": "#F0E4CD", "source": "ASSUMED", "note": "nhìn bằng mắt"}}
    assert client.put(f"{M}/papers/{paper['id']}/specs", headers=mgr, json={"specs": measured}).status_code == 200
    again = client.put(f"{M}/papers/{paper['id']}/face", headers=head, content=_ruled_sheet(pitch_mm=9.0, first_mm=40.0, lines=17)).json()["specs"]
    assert again["line_pitch_mm"] == {"value": 8.2, "source": "MEASURED", "unit": "mm"}        # measured: untouched
    assert again["tone_hex"]["note"] == "nhìn bằng mắt"                                        # a person's own estimate: untouched
    assert again["first_line_mm"]["value"] == pytest.approx(40.0, abs=0.4)                     # read again from the new picture

    plain = client.put(f"{M}/papers/{paper['id']}/face", headers=head, content=_sheet_png(740, 1050)).json()["specs"]
    assert "first_line_mm" not in plain and "margin_left_mm" not in plain                      # the new picture has no lines
    assert plain["line_pitch_mm"]["source"] == "MEASURED" and plain["tone_hex"]["note"] == "nhìn bằng mắt"

    other = _paper(client, mgr, size="A5")
    kept = client.put(f"{M}/papers/{other['id']}/face?read=false", headers=head, content=_ruled_sheet())
    assert kept.status_code == 200 and kept.json()["specs"] == {} and kept.json()["face_url"]   # only the picture, when asked so
