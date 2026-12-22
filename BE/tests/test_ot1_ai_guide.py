"""2026-12-19: OT-1 recovery steered by what the AI said about the photo (`stroke_ai/ai_guide.py`). The AI is a scripted
answer here: these tests show what the server does with a reading and an analysis (which settings it tries, what it keeps,
what it warns about), never how well a real model reads a photo: that has not been measured (`scripts/try_ot1_guide.py` is how to)."""
from types import SimpleNamespace

import cv2
import numpy as np

from app.services.ai import htr, photo_check
from app.services.stroke_ai import ai_guide as G
from app.services.stroke_ai import engine
from app.services.stroke_ai import htr_align
from app.services.stroke_ai import recovery_v2 as R2

LINES = ["co cong mai sat", "co ngay nen kim", "hen gap lai ban"]
TEXT = "\n".join(LINES)


def _photo(lit_middle: bool = False) -> bytes:
    """Three lines on a pink sheet filling the photo. `lit_middle`: only the middle is lit, so the bright part looks like a
    sheet lying on a darker ground of the same colour and the outline found runs through the outer letters."""
    h, w = 900, 1200
    img = np.zeros((h, w, 3), np.float32)
    img[:] = (200, 170, 235)
    if lit_middle:
        m = np.full((h, w), 0.62, np.float32)
        m[150:750, 330:880] = 1.0
        img *= cv2.GaussianBlur(m, (0, 0), 12)[..., None]
    img = np.clip(img, 0, 255).astype(np.uint8)
    for k, t in enumerate(LINES):
        cv2.putText(img, t, (40, 260 + 190 * k), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 3.6, (60, 30, 30), 6, cv2.LINE_AA)
    return cv2.imencode(".png", img)[1].tobytes()


def _gen(src: engine.ImageSource) -> engine.Generated:
    return engine.generate_ot1([src], paper_size="A5", v_max_mm_s=40.0, pen_category="GEL", chars=40, recovery_engine="v2")


def _points(gen: engine.Generated) -> list:
    return [s.points for s in gen.pages[0].strokes]


# ---- the answer -----------------------------------------------------------------------------------------------------------
def test_only_the_keys_and_values_asked_for_are_kept_of_the_analysis():
    got = G.clean_analysis({"paper": "coloured", "ruled": "yes", "sheet": "SIDEWAYS", "damage": "TORN", "lines": 3,
                            "draw": "M 0 0 L 9 9"})
    assert got == {"paper": "COLOURED", "damage": "TORN", "lines": 3}
    assert G.clean_analysis("giấy hồng") == {} and G.clean_analysis({"ruled": False, "lines": True}) == {"ruled": False}


class Reader:
    name, model = "gemini", "gemini-test"

    def __init__(self, answer: str):
        self.answer, self.prompts = answer, []

    def read(self, jpeg, prompt=htr.PROMPT):
        self.prompts.append(prompt)
        return htr.Transcript(self.name, self.model, self.answer, "STOP", 900, 40)


def test_the_ot1_instruction_asks_the_same_two_answers_and_the_analysis_is_kept_cleaned():
    assert photo_check._ISSUE_RULES in photo_check.OT1_PROMPT and photo_check._RULES in photo_check.OT1_PROMPT
    r = photo_check.check(b"\xff\xd8x", [Reader('{"issues": [], "analysis": {"paper": "AGED", "sheet": "nope"}, '
                                                '"transcript": "xin chào"}')], photo_check.OT1_PROMPT)
    assert r.status == "CHECKED" and r.analysis == {"paper": "AGED"} and r.summary()["analysis"] == {"paper": "AGED"}
    r = photo_check.check(b"\xff\xd8x", [Reader('{"issues": ["BLURRY"], "transcript": "xin chào"}')], photo_check.OT1_PROMPT)
    assert r.status == "CHECKED" and r.issues == ["BLURRY"] and r.analysis is None and "analysis" not in r.summary()


def test_a_guide_needs_the_customers_consent_and_a_usable_answer():
    ai = {"status": "CHECKED", "transcript": "xin chào bạn", "analysis": {"paper": "WHITE", "x": 1}}
    assert G.from_quality({"ai_consent": True, "ai": ai}) == G.Guide("xin chào bạn", {"paper": "WHITE"})
    assert G.from_quality({"ai": ai}) is None                                            # the box was not ticked
    assert G.from_quality({"ai_consent": True, "ai": {**ai, "status": "SKIPPED"}}) is None
    assert G.from_quality({"ai_consent": True, "ai": {**ai, "transcript": " "}}) is None
    assert G.from_quality(None) is None


# ---- the score ------------------------------------------------------------------------------------------------------------
def _row(*xs: float, y: float = 10.0):
    return [SimpleNamespace(region_no=n, bbox=(x, y, x + 12.0, y + 5.0)) for n, x in enumerate(xs, start=1)]


def test_words_of_the_reading_without_ink_are_listed_as_missing():
    regs = _row(10, 26, 42)
    assert htr_align.match(regs, "một hai ba")["skipped"] == []
    c = G.score(_row(10, 26, 42, 58), "một hai ba bốn\nnăm sáu")     # a second line read, one line of ink
    assert c.words == 6 and c.missing == ("năm",) and c.lost == 1 and c.coverage == 0.833 and not c.good and not c.short
    c = G.score(_row(10, 26, 42, 58, 74, 90), "một hai ba bốn năm sáu bảy tám chín")
    assert c.coverage == 1.0 and c.misfit > G.FIT_OK and not c.good   # every word squeezed onto some ink: a bad fit instead
    assert G.score(regs, "một hai ba").coverage == 1.0
    c = G.score(regs, "một hai ba bốn năm sáu bảy")                 # far more words than ink: not laid over it, but short
    assert c.short == 4 == c.lost and c.missing == () and c.coverage < G.GOOD and not c.good


def test_a_reading_that_cannot_judge_the_page_judges_nothing():
    regs = _row(10, 26, 42)
    assert G.score(regs, "một [?]") is None                                              # too short
    assert G.score([], "một hai ba") is None


def test_the_plan_follows_the_analysis_and_never_repeats_the_first_run():
    assert G.plan(G.Guide("x", {"paper": "COLOURED"}), tone_used=True)[0] == R2.Options(tone="dark")
    assert G.plan(G.Guide("x", {"sheet": "FILLS_PHOTO", "ruled": False, "paper": "WHITE"})) == [
        R2.Options(sheet="full"), R2.Options(ruling=False, folds=False)]
    assert G.plan(G.Guide("x", {"sheet": "ON_BACKGROUND", "paper": "WHITE"})) == [R2.Options(tone="off")]
    assert G.plan(G.Guide("x", {})) == [R2.Options(sheet="full")]
    assert all(o != R2.DEFAULT for a in ({}, {"sheet": "CUT_OFF"}, {"ruled": True, "damage": "NONE"}) for o in G.plan(G.Guide("x", a)))


# ---- the recovery ---------------------------------------------------------------------------------------------------------
def test_without_a_guide_or_with_default_options_the_recovery_is_what_it_was():
    data = _photo(lit_middle=True)
    a, b = R2.recover_page(data, paper_size="A5"), R2.recover_page(data, paper_size="A5", options=R2.Options())
    assert [s.points for s in a[0].strokes] == [s.points for s in b[0].strokes]
    gen = _gen(engine.ImageSource(data))
    assert "ai" not in gen.engine["pages"][0] and "AI_WORDS_MISSING" not in gen.warnings
    assert _points(gen) == [s.points for s in a[0].strokes]


def test_a_good_first_result_is_kept_and_nothing_else_is_tried(monkeypatch):
    calls = []
    real = R2.recover_page
    monkeypatch.setattr(R2, "recover_page", lambda *a, **k: calls.append(k.get("options")) or real(*a, **k))
    gen = _gen(engine.ImageSource(_photo(), guide=G.Guide(TEXT, {"sheet": "FILLS_PHOTO"})))
    ai = gen.engine["pages"][0]["ai"]
    assert calls == [None] and ai["chosen"] == 0 and len(ai["tried"]) == 1
    assert ai["words_expected"] == 12 and ai["words_missing"] == 0 and "AI_WORDS_MISSING" not in gen.warnings


def test_letters_lost_to_a_wrong_outline_come_back_with_the_setting_the_analysis_suggests():
    data = _photo(lit_middle=True)
    plain = _gen(engine.ImageSource(data))
    gen = _gen(engine.ImageSource(data, guide=G.Guide(TEXT, {"sheet": "FILLS_PHOTO", "paper": "COLOURED"})))
    ai = gen.engine["pages"][0]["ai"]
    assert ai["tried"][0]["options"] == R2.Options().summary() and ai["tried"][ai["chosen"]]["options"]["sheet"] == "full"
    assert ai["tried"][ai["chosen"]]["misfit"] < ai["tried"][0]["misfit"]
    assert len(gen.pages[0].strokes) > len(plain.pages[0].strokes)
    assert gen.engine["pages"][0]["paper"] is None                                       # the whole photo was the sheet
    whole = R2.recover_page(data, paper_size="A5", options=R2.Options(sheet="full"))
    assert _points(gen) == [s.points for s in whole[0].strokes]                          # the engine's own strokes, nothing drawn


def test_words_still_missing_after_every_try_are_a_warning_with_the_words():
    gen = _gen(engine.ImageSource(_photo(), guide=G.Guide(TEXT + "\nxin cam on ban rat nhieu\nhen ngay gap lai nhe", {})))
    ai = gen.engine["pages"][0]["ai"]
    assert "AI_WORDS_MISSING" in gen.warnings and ai["words_missing"] >= 5 and ai["missing"] == []
    assert len(ai["tried"]) == 2 and ai["chosen"] == 0                                   # the other setting did not do better


def test_a_reading_that_judges_nothing_leaves_the_recovery_alone():
    gen = _gen(engine.ImageSource(_photo(lit_middle=True), guide=G.Guide("[?]", {"sheet": "FILLS_PHOTO"})))
    ai = gen.engine["pages"][0]["ai"]
    assert ai["chosen"] == 0 and len(ai["tried"]) == 1 and ai["words_missing"] is None and "AI_WORDS_MISSING" not in gen.warnings


# ---- coloured, mottled paper: the ink by the pen's darkness ---------------------------------------------------------------
def _kraft() -> bytes:
    """Violet writing on mottled, ruled kraft paper lying on a dark table (the owner's letter, drawn)."""
    rng = np.random.default_rng(7)
    h, w = 1000, 1300
    img = np.zeros((h, w, 3), np.float32)
    img[:] = (60, 45, 40)                                                   # the table
    sheet = np.zeros((820, 1100, 3), np.float32)
    sheet[:] = (120, 165, 195)                                              # kraft (BGR)
    blot = cv2.GaussianBlur(rng.normal(0, 1, sheet.shape[:2]).astype(np.float32), (0, 0), 9)
    sheet *= (1.0 + 0.9 * blot)[..., None]                                  # mottling
    sheet += rng.normal(0, 5, sheet.shape).astype(np.float32)              # grain
    sheet = np.clip(sheet, 0, 255).astype(np.uint8)
    for y in range(120, 800, 95):
        cv2.line(sheet, (40, y), (1060, y), (70, 95, 115), 2, cv2.LINE_AA)  # brown printed ruling
    for k, t in enumerate(LINES):
        cv2.putText(sheet, t, (70, 205 + 190 * k), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 3.2, (110, 45, 70), 4, cv2.LINE_AA)
    img[90:910, 100:1200] = sheet
    return cv2.imencode(".png", np.clip(img, 0, 255).astype(np.uint8))[1].tobytes()


def test_expected_pieces_counts_letters_marks_dots_and_punctuation():
    assert G.expected_pieces("co") == 2 and G.expected_pieces("có") == 3 and G.expected_pieces("gì") == 3     # ì: no dot
    assert G.expected_pieces("đi") == 4 and G.expected_pieces("ư") == 1 and G.expected_pieces("ấ,") == 4
    assert G.expected_pieces("[?] ...") == 0


def test_on_coloured_paper_the_ink_by_darkness_is_tried_and_kept_unless_the_reading_says_it_is_worse():
    data = _kraft()
    first = R2.recover_page(data, paper_size="A5")
    if first[2]["tone"] is None:                         # the drawn page was not taken for coloured paper: nothing to try
        assert G.plan(G.Guide(TEXT, {"paper": "COLOURED"}), tone_used=False)[0] != R2.Options(tone="dark")
        return
    dark = R2.recover_page(data, paper_size="A5", options=R2.Options(tone="dark"))
    assert dark[2]["tone"]["ink"] == "dark" and dark[2]["tone"]["strokes_trimmed"] == 0
    gen = _gen(engine.ImageSource(data, guide=G.Guide(TEXT, {"paper": "COLOURED", "ruled": True, "sheet": "ON_BACKGROUND"})))
    ai = gen.engine["pages"][0]["ai"]
    assert ai["tried"][1]["options"]["tone"] == "dark"                                   # always tried on coloured paper
    a, b = ai["tried"][0], ai["tried"][1]
    took = ai["chosen"] == 1
    assert took == (b["coverage"] >= a["coverage"] and b["misfit"] <= G.FIT_SAME * a["misfit"]
                    and b["excess"] <= G.PIECES_SAME * a["excess"])
    worse = G.Coverage(12, (), 0.0, 6.0, excess=1.0)
    assert G.better(G.Coverage(12, (), 0.0, 6.2, excess=1.1), worse, preferred=True)
    assert not G.better(G.Coverage(12, (), 0.0, 6.2, excess=1.1), worse)                 # an ordinary setting must gain
    assert not G.better(G.Coverage(12, (), 0.0, 7.0, excess=1.0), worse, preferred=True)  # fits worse
    assert not G.better(G.Coverage(12, (), 0.0, 6.0, excess=1.4), worse, preferred=True)  # falls into many more pieces
    assert not G.better(G.Coverage(12, ("a",), 0.0, 5.0, excess=1.0), worse, preferred=True)   # lost a word
    assert _points(gen) == [s.points for s in (dark if took else first)[0].strokes]


def test_white_paper_never_gets_the_ink_by_darkness():
    assert R2.Options(tone="dark") not in G.plan(G.Guide(TEXT, {"paper": "WHITE"}), tone_used=True)
    a = R2.recover_page(_photo(), paper_size="A5")
    b = R2.recover_page(_photo(), paper_size="A5", options=R2.Options(tone="dark"))      # no tone found: the same recovery
    assert [s.points for s in a[0].strokes] == [s.points for s in b[0].strokes]


# ---- 2026-12-20: the AI is help, never a condition; the customer is told how the page was restored

def test_what_the_ai_did_for_a_photo_is_named_without_a_provider():
    assert G.ai_state(None) == "NONE"
    assert G.ai_state({"ai": {"status": "CHECKED"}}) == "NONE"                      # no consent: it was never asked
    assert G.ai_state({"ai_consent": True}) == "NONE"                               # consent, the check switched off
    assert G.ai_state({"ai_consent": True, "ai": {"status": "SKIPPED"}}) == "UNAVAILABLE"
    assert G.ai_state({"ai_consent": True, "ai": {"status": "FAILED"}}) == "FAILED"
    assert G.ai_state({"ai_consent": True, "ai": {"status": "CHECKED"}}) == "OK"
    assert G.ai_state({"ai_consent": True, "ai": {"status": "CHECKED", "ink": {"status": "FAILED"}}}) == "PICTURE_FAILED"
    assert G.ai_state({"ai_consent": True, "ai": {"status": "CHECKED", "ink": {"status": "DRAWN", "uri": "x"}}}) == "OK"


def test_how_a_page_was_restored_says_system_or_system_and_ai():
    assert G.restored("NONE", None) == {"by": "SYSTEM", "ai": "NONE"}
    assert G.restored("FAILED", None) == {"by": "SYSTEM", "ai": "FAILED"}
    assert G.restored("OK", None) == {"by": "SYSTEM", "ai": "ERROR"}                # a guide there was, its steps broke
    assert G.restored("OK", {"chosen": 0}) == {"by": "SYSTEM", "ai": "CHECKED"}
    assert G.restored("PICTURE_FAILED", {"chosen": 0}) == {"by": "SYSTEM", "ai": "PICTURE_FAILED"}
    assert G.restored("OK", {"chosen": 2}) == {"by": "SYSTEM_AI", "ai": "READING"}
    assert G.restored("OK", {"chosen": 0, "ink_map": {"status": "NOT_USED"}}) == {"by": "SYSTEM", "ai": "PICTURE_UNFIT"}
    assert G.restored("OK", {"chosen": 1, "ink_map": {"status": "USED", "mode": "follow"}}) == {"by": "SYSTEM_AI", "ai": "PICTURE"}


def test_every_page_of_a_restoration_says_how_it_was_restored():
    gen = _gen(engine.ImageSource(_photo()))
    assert gen.engine["pages"][0]["restored"] == {"by": "SYSTEM", "ai": "NONE"}
    gen = _gen(engine.ImageSource(_photo(), ai_state="FAILED"))
    assert gen.engine["pages"][0]["restored"] == {"by": "SYSTEM", "ai": "FAILED"}


def test_a_fault_in_the_guided_steps_leaves_the_systems_own_recovery(monkeypatch):
    data = _photo()
    plain = _gen(engine.ImageSource(data))

    def broken(*_a, **_k):
        raise RuntimeError("an answer nobody foresaw")
    monkeypatch.setattr(engine, "_guided", broken)
    gen = _gen(engine.ImageSource(data, guide=G.Guide(TEXT, {"sheet": "FILLS_PHOTO"}), ai_state="OK"))
    assert _points(gen) == _points(plain)
    assert gen.engine["pages"][0]["restored"] == {"by": "SYSTEM", "ai": "ERROR"}
    assert "ai" not in gen.engine["pages"][0]


def test_a_picture_that_is_not_a_picture_never_stops_the_restoration():
    data = _photo()
    plain = _gen(engine.ImageSource(data))
    gen = _gen(engine.ImageSource(data, guide=G.Guide(TEXT, {"sheet": "FILLS_PHOTO"}, ink=b"not a picture"), ai_state="OK"))
    assert _points(gen) == _points(plain)
    assert gen.engine["pages"][0]["restored"]["by"] == "SYSTEM"


def _service(painter=None, readers=None):
    from app.services import photo_ai
    svc = photo_ai.PhotoAiService.__new__(photo_ai.PhotoAiService)
    svc._painter, svc._readers, svc.session, svc.customer, svc.ip = painter, readers, None, None, None
    svc.storage = SimpleNamespace(read=lambda uri: b"x", write=lambda *a: None)
    svc.setting = lambda key: {"htr_daily_pages": 10 ** 6}.get(key, True)
    return svc, photo_ai


def test_a_painter_that_breaks_or_has_no_time_left_gives_no_picture_and_no_error():
    class Broken:
        model, timeout = "painter", 120.0

        def draw(self, *_a, **_k):
            raise RuntimeError("the line dropped")
    svc, photo_ai = _service(Broken())
    row = SimpleNamespace(file_url="orders/1/a.jpg")
    out = svc._ink(row, b"jpeg")
    assert out["status"] == "FAILED" and "uri" not in out
    assert svc._ink(row, b"jpeg", seconds=3.0) == {"status": "FAILED", "model": "painter", "reason": "NO_TIME"}
    svc._ink(row, b"jpeg", seconds=45.0)
    assert svc._painter.timeout == 45.0                     # the picture gets what is left, never its full two minutes


def test_whatever_the_ai_check_does_the_upload_goes_on_with_the_systems_check(monkeypatch):
    svc, photo_ai = _service(readers=[SimpleNamespace(name="reader")])
    monkeypatch.setattr(photo_ai, "reads_today", lambda session: 0)
    monkeypatch.setattr(photo_ai.usage, "blocked", lambda session: None)

    def broken(*_a, **_k):
        raise ConnectionError("no network")
    monkeypatch.setattr(svc, "_auto", broken)
    row = SimpleNamespace(kind=next(iter(photo_ai.KINDS)), mime_type="image/jpeg", file_url="orders/1/a.jpg",
                          quality_result={"issues": [], "blocking": []})
    svc.auto(SimpleNamespace(id=1), row)
    assert row.quality_result["ai"]["status"] == "FAILED" and row.quality_result["blocking"] == []
    assert G.ai_state(row.quality_result) == "FAILED" and G.from_quality(row.quality_result) is None


def test_a_restoration_is_laid_on_another_sheet_without_recovering_it_again():
    """Owner 2026-12-21: choosing the paper at the materials step drew the photo again, and the customer got another
    restoration than the one seen at step 1. The strokes already drawn are moved to the new sheet exactly where the
    recovery itself would have put them."""
    from app.services import sketch_geometry as geo
    data = _photo()

    def doc(size):
        gen = engine.generate_ot1([engine.ImageSource(data)], paper_size=size, v_max_mm_s=40.0, pen_category="GEL",
                                  chars=40, recovery_engine="v2")
        return geo.from_generated(gen.pages, gen.engine, gen.regions)

    a4, a5 = doc("A4"), doc("A5")
    moved = geo.refit(a4, "A5")
    assert moved is not None and moved["pages"][0]["paper_size"] == "A5"
    assert (moved["pages"][0]["width_mm"], moved["pages"][0]["height_mm"]) == (a5["pages"][0]["width_mm"], a5["pages"][0]["height_mm"])
    assert [s["id"] for s in moved["pages"][0]["strokes"]] == [s["id"] for s in a4["pages"][0]["strokes"]]   # the same strokes
    for got, want in zip(moved["pages"][0]["strokes"], a5["pages"][0]["strokes"]):
        assert len(got["points"]) == len(want["points"])
        assert max(abs(g[i] - w[i]) for g, w in zip(got["points"], want["points"]) for i in (0, 1)) <= 0.03
    for got, want in zip(moved["pages"][0]["words"], a5["pages"][0]["words"]):
        assert max(abs(g - w) for g, w in zip(got["bbox"], want["bbox"])) <= 0.05
    assert moved["engine"]["pages"][0]["placement"] == a5["engine"]["pages"][0]["placement"]
    assert a4["pages"][0]["paper_size"] == "A4"                                    # the drawing it came from is untouched
    assert geo.refit({**a4, "engine": {**a4["engine"], "pages": [{}]}}, "A5") is None      # no frame recorded: draw again


def test_an_ai_picture_that_breaks_the_recovery_leaves_its_reason_on_the_order(monkeypatch):
    """Owner 2026-12-21 (orders 20766, 20770): on the server the AI's picture was there and the system's own drawing came
    back, with nothing on the order saying why. The reason is kept beside the attempts."""
    from app.services.stroke_ai import recovery_v2
    real = recovery_v2.recover_page

    def broken(data, **kw):
        if kw.get("ink_hint"):
            raise MemoryError("Unable to allocate 32.0 MiB")
        return real(data, **kw)

    monkeypatch.setattr(recovery_v2, "recover_page", broken)
    gen = _gen(engine.ImageSource(_photo(), guide=G.Guide(TEXT, {"sheet": "FILLS_PHOTO"}, ink=b"not used here")))
    ai = gen.engine["pages"][0]["ai"]
    assert ai["chosen"] == 0 and ai["ink_map"]["status"] == "NOT_USED"
    assert ai["ink_map"]["why"] == {"status": "ERROR", "detail": "MemoryError: Unable to allocate 32.0 MiB"}


def test_far_more_strokes_than_letters_is_noise():
    """Owner 2026-12-22 (order 20816): 1,160 strokes for a three-line poem, nearly all of them the grain of the paper."""
    poem = "Ngủ sớm đi\nVì trong mơ\nCái gì cũng có"
    assert G.mostly_noise(1160, poem) and not G.mostly_noise(80, poem)
    assert not G.mostly_noise(99, "a b") and not G.mostly_noise(5000, "[?]") and not G.mostly_noise(5000, "")


def test_a_drawing_that_is_mostly_noise_carries_a_warning(monkeypatch):
    monkeypatch.setattr(G, "NOISE_MIN", 5)
    guide = G.Guide(TEXT, {"sheet": "FILLS_PHOTO"})
    assert "TOO_MANY_STROKES" not in _gen(engine.ImageSource(_photo(), guide=guide)).warnings
    monkeypatch.setattr(G, "NOISE_PER_LETTER", 0.1)
    assert "TOO_MANY_STROKES" in _gen(engine.ImageSource(_photo(), guide=guide)).warnings
    assert "TOO_MANY_STROKES" not in _gen(engine.ImageSource(_photo())).warnings          # nothing was read: not judged
