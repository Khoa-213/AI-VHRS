"""OT-1: the AI's clean picture of the writing as a MAP (`stroke_ai/ink_hint.py`, `ai/ink_image.py`). No database, no
network: the provider is a scripted transport and the "AI picture" is drawn here."""
from __future__ import annotations

import base64
import json

import cv2
import httpx
import numpy as np

from app.services.ai import ink_image
from app.services.stroke_ai import ai_guide as G
from app.services.stroke_ai import ink_hint as H
from app.services.stroke_ai import recovery as v1
from app.services.stroke_ai import recovery_v2 as R2

PEN = 3.0


def _sheet(seed: int = 3) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """A flattened grey sheet (255 = paper) with grain, two printed ruled lines and pen lines 3 px wide: two written
    clearly, a FAINT one that goes on from the first, a faint one standing alone, and a faint LEVEL one (a flourish)."""
    rng = np.random.default_rng(seed)
    h, w = 420, 620
    dark = np.abs(cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 1.2)) * 14
    for y in (150, 300):
        cv2.line(dark, (0, y), (w - 1, y), 70, 2, cv2.LINE_AA)                    # printed ruling
    shapes = {
        "clear_a": np.array([(60, 120), (100, 60), (140, 120), (180, 60)]),
        "clear_b": np.array([(320, 260), (360, 200), (400, 260), (440, 200)]),
        "faint_on": np.array([(180, 60), (220, 110), (260, 70), (300, 110)]),      # continues clear_a
        "faint_alone": np.array([(470, 80), (500, 40), (530, 90), (560, 50)]),
        "faint_level": np.array([(60, 230), (110, 227), (160, 229)]),      # short: a long level line is ruling
    }
    masks = {}
    for name, pts in shapes.items():
        m = np.zeros((h, w), np.float32)
        cv2.polylines(m, [pts.astype(np.int32)], False, 1.0, 3, cv2.LINE_AA)
        masks[name] = m
        dark = np.maximum(dark, m * (150 if name.startswith("clear") else 34))
    flat = np.clip(255 - dark, 0, 255).astype(np.uint8)
    return cv2.GaussianBlur(flat, (3, 3), 0), {k: ((v > 0.5) * 255).astype(np.uint8) for k, v in masks.items()}


def _found(masks: dict[str, np.ndarray]) -> np.ndarray:
    """What the recovery finds by itself: the clear lines, a stub of ruling and a speck of grain."""
    ink = masks["clear_a"] | masks["clear_b"]
    ink[149:151, 500:520] = 255                                                   # a stub of the ruled line
    ink[350:353, 90:93] = 255                                                     # a speck
    return ink


def _picture(masks: dict[str, np.ndarray], names, shift=(2, -1)) -> np.ndarray:
    """The "AI's picture": the named lines in black on white, drawn a little thicker and a little off."""
    pic = np.full(next(iter(masks.values())).shape, 255, np.uint8)
    for n in names:
        pic[cv2.dilate(masks[n], np.ones((3, 3), np.uint8)) > 0] = 0
    return cv2.warpAffine(pic, np.float32([[1, 0, shift[0]], [0, 1, shift[1]]]), pic.shape[::-1], borderValue=255)


def _share(out: np.ndarray, mask: np.ndarray) -> float:
    """Share of a line that the ink now runs along (within 2 px)."""
    return float(((cv2.dilate(out, np.ones((5, 5), np.uint8)) > 0) & (mask > 0)).sum()) / float((mask > 0).sum())


ALL = ("clear_a", "clear_b", "faint_on", "faint_alone", "faint_level")


def test_faint_lines_the_map_points_at_are_taken_from_the_photo():
    flat, masks = _sheet()
    ink = _found(masks)
    out, dropped, _added, info = H.apply(ink, flat, _picture(masks, ALL), PEN)
    assert info["status"] == "USED" and info["mode"] == "follow"
    for name in ("faint_on", "faint_alone", "faint_level"):
        assert _share(ink, masks[name]) < 0.2, name                               # lost without the map
        assert _share(out, masks[name]) > 0.7, (name, _share(out, masks[name]))
    for name in ("clear_a", "clear_b"):
        assert _share(out, masks[name]) > 0.97, name                              # the clear lines stay (within 2 px)


def test_the_map_is_the_master_a_line_the_photo_does_not_show_is_still_drawn():
    """Owner 2026-12-19: the AI's picture is the drawing, the recovery traces it. A line of the picture the photo shows
    nothing of used to be left out as the model's invention; it is now drawn, and counted for the Staff."""
    flat, masks = _sheet()
    ink = _found(masks)
    made_up = np.zeros_like(ink)
    cv2.polylines(made_up, [np.array([(330, 350), (420, 380), (520, 345)], np.int32)], False, 255, 3)   # the AI invents a stroke
    pic = _picture(masks, ("clear_a", "clear_b"))
    pic[cv2.warpAffine(made_up, np.float32([[1, 0, 2], [0, 1, -1]]), pic.shape[::-1]) > 0] = 0
    out, _, _, info = H.apply(ink, flat, pic, PEN)
    assert info["status"] == "USED" and info["mode"] == "follow"
    assert _share(out, made_up) > 0.7
    assert info["not_in_photo"] >= 1


def test_ruling_is_never_added_even_under_a_word():
    flat, masks = _sheet()
    ink = _found(masks)
    pic = _picture(masks, ALL)
    cv2.line(pic, (40, 150), (400, 150), 0, 3)                                    # the AI drew a ruled line as a stroke
    out, _, _, _ = H.apply(ink, flat, pic, PEN)
    rule = np.zeros_like(ink)
    rule[149:151, 40:400] = 255
    assert _share(out & ~ink, rule) < 0.05 or float(((out > 0) & (ink == 0) & (rule > 0)).sum()) < 40


def test_small_pieces_the_map_does_not_have_are_dropped_and_large_ones_kept():
    flat, masks = _sheet()
    ink = _found(masks)
    out, dropped, _added, info = H.apply(ink, flat, _picture(masks, ("clear_a",)), PEN)   # the AI left the second line out
    assert info["status"] in ("USED", "MISALIGNED")
    if info["status"] == "USED":
        assert out[149:151, 500:520].max() == 0 and out[350:353, 90:93].max() == 0     # stub and speck gone
        assert _share(out, masks["clear_b"]) > 0.95                                   # a whole line is never dropped
        assert dropped is not None and info["dropped_pieces"] == 2


def test_a_map_without_the_painted_decoration_is_still_followed():
    """Order 20764 (2026-12-20): a poem on a sheet with painted flowers. Most of the recovery's own ink is the flowers,
    which the AI rightly leaves out; the map lies exactly over the writing, so it is followed and the flowers go."""
    flat, masks = _sheet()
    ink = _found(masks)
    for cx in (150, 300, 450):
        cv2.circle(ink, (cx, 300), 28, 255, -1)                                        # thick painted shapes
    out, _dropped, _added, info = H.apply(ink, flat, _picture(masks, ("clear_a", "clear_b")), PEN)
    assert info["status"] == "USED" and info["mode"] == "follow", info
    assert out[290:310, 290:310].max() == 0                                            # no flower in the drawing
    assert _share(out, masks["clear_a"]) > 0.9 and _share(out, masks["clear_b"]) > 0.9


def test_a_map_that_does_not_match_the_ink_is_not_used():
    flat, masks = _sheet()
    ink = _found(masks)
    other = np.full(ink.shape, 255, np.uint8)
    cv2.putText(other, "xyz", (150, 380), cv2.FONT_HERSHEY_SIMPLEX, 2.0, 0, 3)
    out, dropped, _added, info = H.apply(ink, flat, other, PEN)
    assert info["status"] == "MISALIGNED" and dropped is None and np.array_equal(out, ink)


def test_load_refuses_what_is_not_black_writing_on_white():
    flat, masks = _sheet()
    png = lambda a: cv2.imencode(".png", a)[1].tobytes()                          # noqa: E731
    assert H.load(png(_picture(masks, ALL)), (420, 620)) is not None
    assert H.load(png(cv2.resize(_picture(masks, ALL), (310, 210))), (420, 620)).shape == (420, 620)   # another size
    assert H.load(png(np.full((420, 620), 255, np.uint8)), (420, 620)) is None    # empty
    assert H.load(png(np.full((420, 620), 20, np.uint8)), (420, 620)) is None     # dark all over
    assert H.load(b"not a picture", (420, 620)) is None and H.load(None, (420, 620)) is None


def test_the_plan_tries_the_map_first_and_prefers_it():
    g = G.Guide("a b c", {"paper": "COLOURED"}, ink=b"x")
    plan = G.plan(g, tone_used=True)
    assert plan[0] == R2.Options(tone="dark", ink="ai") and plan[1] == R2.Options(tone="dark")
    assert G.always(plan[0]) and G.plan(G.Guide("a b c", {}, ink=b"x"))[0] == R2.Options(ink="ai")
    assert R2.Options(ink="ai").summary()["ink"] == "ai" and "ink" not in R2.Options().summary()


def test_ink_uri_needs_consent_and_a_drawn_picture():
    q = {"ai_consent": True, "ai": {"status": "CHECKED", "transcript": "a", "ink": {"status": "DRAWN", "uri": "o/1/p.jpg.ink.png"}}}
    assert G.ink_uri(q) == "o/1/p.jpg.ink.png"
    assert G.ink_uri({**q, "ai_consent": False}) is None
    assert G.ink_uri({"ai_consent": True, "ai": {"status": "CHECKED", "ink": {"status": "FAILED"}}}) is None
    assert G.from_quality(q, b"png").ink == b"png" and G.from_quality(q).ink is None


def test_recovery_without_a_picture_is_unchanged_by_the_option():
    page = np.full((500, 700, 3), 255, np.uint8)
    cv2.putText(page, "mot la thu", (60, 250), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 2.4, (40, 30, 30), 3, cv2.LINE_AA)
    data = cv2.imencode(".png", page)[1].tobytes()
    a = R2.recover_page(data, paper_size="A5")
    b = R2.recover_page(data, paper_size="A5", options=R2.Options(ink="ai"))                   # no picture given
    c = R2.recover_page(data, paper_size="A5", options=R2.Options(ink="ai"), ink_hint=b"junk")
    assert [s.points for s in a[0].strokes] == [s.points for s in b[0].strokes] == [s.points for s in c[0].strokes]
    assert a[2]["ink_map"] is None and b[2]["ink_map"] is None and c[2]["ink_map"] == {"status": "UNREADABLE"}


# ---- the provider ---------------------------------------------------------------------------------------------------------
def _painter(answer: dict, status: int = 200):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"], seen["key"] = str(request.url), json.loads(request.content), request.headers.get("x-goog-api-key")
        return httpx.Response(status, json=answer)
    return ink_image.GeminiInkPainter("k-test", "img-model", transport=httpx.MockTransport(handler)), seen


def test_painter_sends_the_photo_and_reads_the_picture():
    png = cv2.imencode(".png", np.full((40, 40), 255, np.uint8))[1].tobytes()
    painter, seen = _painter({"candidates": [{"content": {"parts": [
        {"text": "here"}, {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png).decode()}}]}}],
        "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 1290}})
    img, attempt = ink_image.draw(b"jpeg-bytes", painter)
    assert img.data == png and img.mime_type == "image/png"
    assert seen["url"].endswith("/models/img-model:generateContent") and seen["key"] == "k-test"
    assert seen["body"]["generationConfig"]["responseModalities"] == ["IMAGE"]
    assert seen["body"]["contents"][0]["parts"][0]["inline_data"]["data"] == base64.b64encode(b"jpeg-bytes").decode()
    assert attempt["ok"] and attempt["kind"] == "ink_image" and attempt["feature"] == "photo_check"
    assert attempt["cost_usd"] and attempt["input_tokens"] == 300 and attempt["output_tokens"] == 1290


def test_painter_failures_never_raise():
    painter, _ = _painter({"candidates": [{"finishReason": "SAFETY", "content": {"parts": [{"text": "no"}]}}]})
    img, attempt = ink_image.draw(b"x", painter)
    assert img is None and attempt["ok"] is False and attempt["reason"] == "BLOCKED"
    assert attempt["detail"] == "SAFETY"                        # the provider's own word is kept (why there is no picture)
    painter, _ = _painter({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})
    assert ink_image.draw(b"x", painter)[1]["detail"] == "PROHIBITED_CONTENT"
    painter, _ = _painter({"error": {"message": "quota"}}, status=429)
    img, attempt = ink_image.draw(b"x", painter)
    assert img is None and attempt["ok"] is False


def test_no_painter_without_a_model_name(monkeypatch):
    from app.core.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "gemini_api_key", "k", raising=False)
    monkeypatch.setattr(s, "gemini_image_model", None, raising=False)
    assert ink_image.configured_painter() is None
    monkeypatch.setattr(s, "gemini_image_model", "img-model", raising=False)
    assert ink_image.configured_painter().model == "img-model"


# ---- following the AI's picture: each piece checked against the picture itself ---------------------------------------------
def _clean_picture() -> np.ndarray:
    """A clean picture as the image model returns it, enlarged: soft-edged black lines on white. A small loop whose bowl
    the soft edges almost fill, a faint grey line going on from a black one, and two marks close together."""
    pic = np.zeros((260, 520), np.float32)
    cv2.ellipse(pic, (90, 130), (14, 18), 0, 0, 360, 0.12, -1, cv2.LINE_AA)          # loop whose bowl is light grey,
    cv2.ellipse(pic, (90, 130), (14, 18), 0, 0, 360, 1.0, 8, cv2.LINE_AA)            # not white: soft edges fill it
    cv2.line(pic, (200, 130), (270, 130), 1.0, 9, cv2.LINE_AA)                       # black line ...
    cv2.line(pic, (270, 130), (340, 128), 0.32, 9, cv2.LINE_AA)                      # ... going on faint
    cv2.line(pic, (420, 100), (450, 100), 1.0, 9, cv2.LINE_AA)                       # two marks, 9 px of white between
    cv2.line(pic, (420, 118), (450, 118), 1.0, 9, cv2.LINE_AA)
    return np.clip(255 - cv2.GaussianBlur(pic, (0, 0), 2.5) * 255, 0, 255).astype(np.uint8)


def _parts(mask: np.ndarray) -> int:
    return cv2.connectedComponents((mask > 0).astype(np.uint8), connectivity=8)[0] - 1


def _holes(mask: np.ndarray) -> int:
    return cv2.connectedComponents((mask == 0).astype(np.uint8), connectivity=4)[0] - 2      # minus label 0 and the outside


def test_followed_lines_keep_loops_open_and_faint_lines_whole():
    big = _clean_picture()
    note: dict = {}
    out = R2._crisp(big, np.full(big.shape, 255, np.uint8), note)
    assert _holes(out[80:180, 50:130]) == 1                                          # the bowl of the loop is open
    assert _parts(out[80:180, 180:360]) == 1                                         # black and faint line: one piece
    assert out[128, 320] == 255                                                      # ... and the faint part is there
    assert note["pieces_checked"] >= 1 and note["holes_shut"] == 0


def test_a_piece_that_disagrees_with_the_picture_is_done_again(monkeypatch):
    big = _clean_picture()
    zone = np.full(big.shape, 255, np.uint8)
    # a first setting that opens nothing: the loop comes out filled, the check sees the core's hole shut and redoes the piece
    monkeypatch.setattr(R2, "CRISP_LADDER", ((0.2, 250, 254),) + R2.CRISP_LADDER)
    note: dict = {}
    out = R2._crisp(big, zone, note)
    assert note["pieces_redone"] >= 1 and note["holes_shut"] == 0
    assert _holes(out[80:180, 50:130]) == 1


def test_painter_asks_for_the_configured_size_and_falls_back_when_it_is_refused(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "gemini_image_size", "2K", raising=False)
    png = cv2.imencode(".png", np.full((40, 40), 255, np.uint8))[1].tobytes()
    good = {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png).decode()}}]}}]}
    painter, seen = _painter(good)
    img, attempt = ink_image.draw(b"x", painter)
    assert seen["body"]["generationConfig"]["imageConfig"] == {"imageSize": "2K"} and attempt["size"] == "2K" and img is not None
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "imageConfig" in body["generationConfig"]:
            return httpx.Response(400, json={"error": {"message": "Unknown name imageSize"}})
        return httpx.Response(200, json=good)
    painter = ink_image.GeminiInkPainter("k", "img-model", transport=httpx.MockTransport(handler))
    img, attempt = ink_image.draw(b"x", painter)
    assert img is not None and attempt["ok"] and attempt["size"] is None and attempt["size_refused"] == "2K"
    assert len(bodies) == 2 and "imageConfig" not in bodies[1]["generationConfig"]
    monkeypatch.setattr(get_settings(), "gemini_image_size", "", raising=False)
    painter, seen = _painter(good)
    ink_image.draw(b"x", painter)
    assert "imageConfig" not in seen["body"]["generationConfig"]


# ------------------------------------------------------------------------------------------------------------------
# the order and direction of the hand (2026-12-19)
# ------------------------------------------------------------------------------------------------------------------
def test_a_path_is_turned_the_way_the_hand_draws_it():
    from app.services.stroke_ai import hand

    down = np.array([[10.0, y] for y in range(0, 60, 3)])
    across = np.array([[x, 20.0] for x in range(0, 60, 3)])
    assert hand.orient(down[::-1])[0, 1] < hand.orient(down[::-1])[-1, 1]            # a stem: from the top down
    assert hand.orient(across[::-1])[0, 0] < hand.orient(across[::-1])[-1, 0]        # a bar: left to right
    t = np.linspace(0.6, 0.6 + 2 * np.pi, 60)
    ring = np.stack([50 + 20 * np.cos(t), 50 + 20 * np.sin(t)], axis=1)              # clockwise on screen, begun low
    o = hand.orient(ring, close_px=5.0)
    assert o[0, 1] <= 31 and np.allclose(o[0], o[-1], atol=3)                        # begun at its top, still closed
    area = np.sum(o[:-1, 0] * o[1:, 1] - o[1:, 0] * o[:-1, 1])
    assert area < 0                                                                  # counter-clockwise, as writers do
    assert np.allclose(hand.orient(hand.orient(down)), hand.orient(down))            # settled: a second pass changes nothing


def test_the_pen_goes_back_over_a_line_rather_than_lift():
    from app.services.stroke_ai import recovery as v1

    ink = np.zeros((160, 200), np.uint8)
    cv2.line(ink, (20, 120), (100, 60), 255, 7, cv2.LINE_AA)                         # up to a junction,
    cv2.line(ink, (100, 60), (100, 40), 255, 7, cv2.LINE_AA)                         # a short tip above it,
    cv2.line(ink, (100, 60), (180, 120), 255, 7, cv2.LINE_AA)                        # and down the other side
    ink = ((ink > 100) * 255).astype(np.uint8)
    plain, _, _ = v1.trace(ink, 5, 0.3)
    note: dict = {}
    joined, _, _ = v1.trace(ink, 5, 0.3, rejoin=5.0, note=note)
    assert len(plain) == 2 and len(joined) == 1 and note["joins"] == 1
    near = cv2.dilate(ink, np.ones((5, 5), np.uint8))
    for x, y in np.round(joined[0]).astype(int):
        assert near[y, x]                                                            # the pen never leaves the ink
    assert len(v1.trace(ink, 5, 0.3, rejoin=0.5)[0]) == 2                            # too far to go back: it lifts


def test_strokes_are_written_line_by_line_word_by_word_marks_after_their_word():
    def bar(x0, x1, y):
        return np.array([[x, y] for x in np.linspace(x0, x1, 12)], float)

    def stem(x, y0, y1):
        return np.array([[x, y] for y in np.linspace(y0, y1, 12)], float)

    strokes = [bar(205, 225, 60),            # 0 a hat over the second word of line 1
               stem(210, 80, 140),           # 1 second word, line 1
               stem(20, 80, 140),            # 2 first word, line 1 ...
               stem(40, 80, 140),            # 3 ... its second letter
               stem(30, 260, 380),           # 4 line 2: a letter that hangs low
               stem(60, 260, 320)]           # 5 line 2
    order = R2._writing_order(strokes, [1, 2, 3, 4, 5, 6])
    assert [i for i, _, _ in order] == [2, 3, 1, 0, 4, 5]
    assert [k for _, k, _ in order] == ["base", "base", "base", "mark", "base", "base"]


def test_a_path_is_drawn_on_to_the_tip_of_its_line():
    """Owner 2026-12-20: the centre line stops half a line width before the end of the ink, so every stroke came out
    short. With `tips` the path ends where the two outlines of the line meet."""
    from app.services.stroke_ai import recovery as V
    ink = np.zeros((80, 260), np.uint8)
    cv2.line(ink, (30, 40), (230, 40), 255, 11)                     # ink from about x = 25 to x = 235
    short = V.trace(ink, 5, 0.3)[0][0]
    whole = V.trace(ink, 5, 0.3, tips=1.5)[0][0]
    span = lambda p: float(p[:, 0].max() - p[:, 0].min())           # noqa: E731
    assert span(whole) > span(short) + 4
    assert 204 <= span(whole) <= 214, span(whole)                   # the ink itself is 213 px long
    assert all(ink[int(round(y)), int(round(x))] > 0 for x, y in whole)


def test_a_picture_larger_than_the_photo_keeps_its_detail():
    """Order 20758: a 2K picture of an 828 px photo was reduced to the photo's size before it was traced. It is now kept
    at its own size, up to what `grow` allows, and never made larger than it came."""
    from app.services.stroke_ai import ink_hint as IH
    big = np.full((2000, 1500), 255, np.uint8)
    cv2.line(big, (200, 300), (1300, 1700), 0, 9)
    png = cv2.imencode(".png", big)[1].tobytes()
    assert IH.load(png, (1000, 750)).shape == (1000, 750)                # as before when nothing is said
    assert IH.load(png, (1000, 750), 3.0).shape == (2000, 1500)          # its own size, not three times the photo
    assert IH.load(png, (1000, 750), 1.5).shape == (1500, 1125)          # the page's limit
    assert IH.load(png, (4000, 3000), 3.0).shape == (4000, 3000)         # a smaller picture is laid on the photo


def test_crumbs_go_and_dots_stay():
    """Order 20758: paths shorter than a line is wide that are no stroke: the path of a speck and a stub beside the
    strokes of a larger piece are dropped; a dot keeps its touch of the pen."""
    from app.services.stroke_ai import recovery_v2 as R
    ink = np.zeros((120, 300), np.uint8)
    cv2.line(ink, (20, 60), (200, 60), 255, 9)                       # a stroke, line width 9
    cv2.circle(ink, (250, 60), 6, 255, -1)                           # a dot (area about 1.4 widths squared)
    ink[20:22, 100:102] = 255                                        # a speck
    line = np.array([[22.0, 60.0], [198.0, 60.0]])
    stub = np.array([[100.0, 63.0], [102.0, 63.0]])                  # beside the stroke, on the same piece
    dot = np.array([[248.0, 60.0], [252.0, 60.0]])
    speck = np.array([[100.0, 20.5], [101.0, 20.5]])
    off = np.array([[150.0, 100.0], [151.0, 100.0]])                 # on no ink at all
    note = {}
    out, comps = R._crumbs(ink, [line, stub, dot, speck, off], [0, 0, 1, 2, 3], 9.0, note)
    assert len(out) == 2 and comps == [0, 1] and note["crumbs_dropped"] == 3
    assert out[0] is line and out[1] is dot
    assert len(R._crumbs(ink, [speck], [0], 9.0)[0]) == 1            # never an empty page


def test_a_stem_is_drawn_down_to_its_foot():
    """Order 20758: the pen takes a stem down to the line and comes back up into the next stroke; the centre line cut
    the corner and left the foot out. A sharp turn with ink going on outside it is drawn out to the point; a gentle
    bend, and a turn where the ink goes on (another stroke), are left alone."""
    from app.services.stroke_ai import recovery as V
    ink = np.zeros((200, 200), np.uint8)
    cv2.line(ink, (60, 30), (60, 150), 255, 9)                       # a stem down to y = 150
    cv2.line(ink, (60, 120), (140, 40), 255, 9)                      # the next stroke leaves it 30 px above the foot
    path = np.concatenate([V._line(np.array([60.0, 30.0]), np.array([60.0, 120.0])),
                           V._line(np.array([60.0, 120.0]), np.array([140.0, 40.0]))[1:]])
    out, made = V._to_corners(path, ink, 9.0, 60.0)
    assert made == 1 and out[:, 1].max() > 140                       # down to the foot (half a pen width before its end)
    assert all(ink[int(round(y)), int(round(x))] > 0 for x, y in out)
    cross = ink.copy()
    cv2.line(cross, (60, 150), (60, 199), 255, 9)                    # the stem goes on: another stroke, not a foot
    assert V._to_corners(path, cross, 9.0, 60.0)[0][:, 1].max() < 140
    bend = np.stack([np.linspace(20, 180, 161), 100 + 10 * np.sin(np.linspace(0, 3, 161))], axis=1)
    assert V._to_corners(bend, np.full((200, 200), 255, np.uint8), 9.0, 22.0)[1] == 0


def test_the_recovery_imports_nothing_the_server_does_not_install():
    """2026-12-21: `ink_hint` imported scikit-image inside a function. It was on the developer's machine, not in
    requirements.txt, so on the server every AI picture broke the recovery and the system's own drawing came back."""
    import ast
    import pathlib
    import sys
    root = pathlib.Path(__file__).resolve().parents[1]
    named = {ln.split("==")[0].split(">=")[0].split("[")[0].strip().lower().replace("_", "-")
             for ln in (root / "requirements.txt").read_text().splitlines() if ln.strip() and not ln.startswith("#")}
    known = {"cv2": "opencv-python-headless", "fpdf": "fpdf2", "HersheyFonts": "hershey-fonts",
             "PIL": "fpdf2", "fontTools": "fpdf2"}     # Pillow and fontTools are installed by fpdf2
    bad = []
    for f in (root / "app" / "services" / "stroke_ai").glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text())):
            mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else [])
            for m in mods:
                top = m.split(".")[0]
                if top in ("app", "__future__") or top in sys.stdlib_module_names:
                    continue
                if known.get(top, top).lower().replace("_", "-") not in named:
                    bad.append(f"{f.name}: {m}")
    assert not bad, bad


def test_the_pen_does_not_go_back_over_the_line_it_has_just_drawn():
    """Owner 2026-12-21 (orders 20771, 20778): joined to save pen lifts, the paths went out along a line and back over it,
    266 times on one page. The robot stops at such a turn, inks the line twice and rounds the tip off, and the page it
    wrote looked worse than the restoration. With `no_back` a join that turns the pen back is not made."""
    from app.services.motion.plan import _dedupe, turn_angles_deg
    from app.services.stroke_ai import recovery as v1
    img = np.zeros((420, 1500), np.uint8)
    cv2.putText(img, "nhuong nhin tu xua", (30, 190), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 4.0, 255, 9, cv2.LINE_AA)
    cv2.putText(img, "dat danh het cho cay", (30, 360), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 4.0, 255, 9, cv2.LINE_AA)
    ink = ((img > 127) * 255).astype(np.uint8)

    def backs(paths):
        return sum(int((turn_angles_deg(_dedupe(p)) > 150).sum()) for p in paths if len(p) > 2)

    def drawn(paths):
        out = np.zeros(ink.shape, np.uint8)
        for p in paths:
            cv2.polylines(out, [np.round(p).astype(np.int32)], False, 255, 9)
        return out

    old = v1.trace(ink, 5, 0.3, rejoin=3.5, rejoin_tip=9.0)[0]
    new = v1.trace(ink, 5, 0.3, rejoin=3.5, rejoin_tip=9.0, no_back=120.0)[0]
    assert backs(old) >= 6                                      # the fault is there without the rule
    assert backs(new) <= backs(old) // 4
    lost = ((drawn(old) > 0) & (drawn(new) == 0)).sum() / (drawn(old) > 0).sum()
    assert lost < 0.01                                          # the same ink is drawn
    assert len(new) < 2.5 * len(old)                            # at the price of pen lifts, not of an explosion of pieces


def _rough_sheet(light_ink: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    """(photo, the ink the recovery takes from it, masks): the writing of `_sheet` on a rough sheet whose grain, thin and
    long like pen lines but much fainter, was taken for ink. `light_ink`: light writing on a dark ground, none of it found."""
    _, masks = _sheet()
    rng = np.random.default_rng(8)
    grain = np.zeros((420, 620), np.uint8)
    for _ in range(420):
        x, y = int(rng.integers(5, 590)), int(rng.integers(5, 400))
        cv2.line(grain, (x, y), (x + int(rng.integers(16, 26)), y + int(rng.integers(8, 16))), 255, 2)
    pen = masks["clear_a"] | masks["clear_b"]
    photo = np.full(pen.shape, 200.0, np.float32)
    photo[grain > 0] -= 14
    photo[pen > 0] = 60
    ink = grain | pen
    if light_ink:
        photo, ink = 255 - photo, grain & ~cv2.dilate(pen, np.ones((9, 9), np.uint8))
    return cv2.GaussianBlur(photo, (3, 3), 0).astype(np.uint8), ink, pen, masks


def test_a_picture_over_the_writing_is_followed_when_the_ink_found_is_the_paper():
    """Order 20816 (2026-12-22): a rough sheet lit from the side. The picture lay exactly on the writing and was refused
    because it left out the grain; the grain was traced instead, 1,160 strokes."""
    photo, ink, pen, masks = _rough_sheet()
    pic = _picture(masks, ("clear_a", "clear_b"), shift=(0, 0))
    assert H.apply(ink, photo, pic, PEN)[3]["status"] == "MISALIGNED"             # without the photo to ask: as before
    out, _, _, info = H.apply(ink, photo, pic, PEN, photo)
    assert info["status"] == "USED" and info["mode"] == "follow" and info["shown"] >= H.SHOWN_MIN, info
    assert _share(out, pen) > 0.95 and (out > 0).sum() < 2.5 * (pen > 0).sum()


def test_light_writing_on_a_dark_ground_is_followed():
    photo, ink, pen, masks = _rough_sheet(light_ink=True)                          # order 20801: white words on a blue sky
    out, _, _, info = H.apply(ink, photo, _picture(masks, ("clear_a", "clear_b"), shift=(0, 0)), PEN, photo)
    assert info["status"] == "USED" and _share(out, pen) > 0.95, info


def test_a_picture_that_is_not_over_the_writing_is_still_refused_on_a_rough_sheet():
    photo, ink, _, masks = _rough_sheet()
    for shift in ((14, 0), (0, 14), (60, 40)):
        info = H.apply(ink, photo, _picture(masks, ("clear_a", "clear_b"), shift=shift), PEN, photo)[3]
        assert info["status"] == "MISALIGNED", (shift, info)


def test_a_picture_that_forgot_half_the_writing_is_still_refused_on_a_rough_sheet():
    photo, ink, _, masks = _rough_sheet()
    info = H.apply(ink, photo, _picture(masks, ("clear_a",), shift=(0, 0)), PEN, photo)[3]
    assert info["status"] == "MISALIGNED" and info["writing_left_out"] > H.LEFT_OUT_MAX, info


def _n_with_a_blot(side: int) -> np.ndarray:
    """An "n" 12 px thick whose right foot ends in the blot of a resting pen, `side` pixels to the left."""
    img = np.zeros((300, 300), np.uint8)
    cv2.line(img, (80, 60), (80, 240), 255, 12, cv2.LINE_AA)
    cv2.ellipse(img, (140, 120), (60, 50), 0, 180, 360, 255, 12, cv2.LINE_AA)
    cv2.line(img, (200, 120), (200, 238), 255, 12, cv2.LINE_AA)
    cv2.line(img, (200, 238), (200 - side, 240), 255, 12, cv2.LINE_AA)
    return ((img > 127) * 255).astype(np.uint8)


def test_the_foot_of_an_n_has_no_hook_and_a_written_hook_stays():
    """Owner 2026-12-22 (order 20817): "m and n end in a hook turned inwards"."""
    from app.services.stroke_ai import recovery as v1

    def foot(ink, **kw):
        ends = [e for p in v1.trace(ink, 5, 0.3, tips=1.5, look=1.3, **kw)[0] for e in (p[0], p[-1])]
        return max(ends, key=lambda e: (e[1] > 200) * (e[0] > 120) * (300 + e[1]))

    blot = _n_with_a_blot(9)
    assert foot(blot)[0] < 193                                                     # the fault is there without the rule
    note: dict = {}
    assert abs(foot(blot, unhook=True, note=note)[0] - 200) < 5 and note["ends_unhooked"] == 1
    written = _n_with_a_blot(40)
    assert foot(written, unhook=True)[0] < 170                                     # a hook the hand wrote is kept


def test_a_pinhole_ring_goes_and_a_written_loop_stays():
    from app.services.stroke_ai import recovery as v1
    line = np.c_[np.arange(0, 100.0), np.full(100, 50.0)]

    def with_loop(r):
        t = np.linspace(0, 2 * np.pi, int(2 * np.pi * r))                          # a step of one pixel, as a traced path has
        ring = np.c_[100 + r * np.sin(t), 50 - r + r * np.cos(t)]
        return np.concatenate([line, ring, line + (100, 0)])

    small, n = v1._unknot([with_loop(4)], 10.0)
    assert n == 1 and np.ptp(small[0][:, 1]) < 3
    big, n = v1._unknot([with_loop(9)], 10.0)
    assert n == 0 and np.ptp(big[0][:, 1]) > 16
    t = np.linspace(0, 2 * np.pi, 25)
    dot = np.c_[4 * np.sin(t), 4 * np.cos(t)]
    assert v1._unknot([dot], 10.0)[1] == 0                                         # a dot is its own ring


def test_a_thick_line_is_cut_at_its_half_dark_edge():
    """Order 20817, 2026-12-22: crumbs in the soft edge of a line grew twigs in its centre line."""
    line = np.full((200, 160), 255, np.uint8)
    cv2.line(line, (60, 30), (60, 150), 0, 16, cv2.LINE_AA)
    big = cv2.GaussianBlur(line, (0, 0), 3)
    mask = ((big < 245) * 255).astype(np.uint8)
    ragged = mask.copy()
    ragged[150:156, 57:63] = 0                                                      # a nick in the foot
    ragged[90:94, 70:73] = 255                                                      # a lump on the side
    out = R2._half(big, ragged, mask | ragged, 18.0)
    rows = [np.nonzero(out[y])[0] for y in range(40, 145)]
    assert max(np.ptp(r) for r in rows) - min(np.ptp(r) for r in rows) <= 1         # the same width all the way down
    assert cv2.connectedComponents(255 - out, connectivity=4)[0] == 2               # no pinhole: the ink and one ground
    assert out[155, 60]                                                             # the nick is filled

    faint = line.copy()
    cv2.line(faint, (60, 60), (130, 60), 215, 3)                                    # a faint hairline off the dark stem
    hair = ((faint < 245) * 255).astype(np.uint8)
    assert R2._half(faint, hair, hair, 18.0)[60, 120]                               # it is no soft edge: it stays


def test_the_curl_at_the_top_of_a_stem_is_the_letters():
    """The horn of "ơ" and "ư" turns at the top of its stroke; only the foot of a stem is straightened."""
    from app.services.stroke_ai import recovery as v1
    ink = np.zeros((200, 200), np.uint8)
    cv2.line(ink, (100, 60), (100, 160), 255, 12)
    cv2.circle(ink, (95, 60), 10, 255, -1)
    down = np.r_[np.c_[np.full(95, 100.0), np.arange(155.0, 60, -1)], np.c_[100 - np.arange(1.0, 9), np.full(8, 60.0)]]
    sk = np.zeros_like(ink)
    q = down.astype(int)
    sk[q[:, 1], q[:, 0]] = 1
    assert v1._unhook([down], ink, sk, 12.0)[1] == 0
    assert v1._unhook([down * (1, -1) + (0, 199)], ink[::-1], sk[::-1], 12.0)[1] == 1


def test_the_haze_round_the_letters_is_not_a_line_and_a_faint_line_is():
    """Order 20828 (owner 2026-12-23): the AI leaves an almost white haze round its letters. A bit of it joined the dot of
    an "i" to its stem and grew marks at the feet of "m" and "n". A faint line that goes on from a stroke stays."""
    pic = np.full((300, 400), 255, np.uint8)
    cv2.line(pic, (60, 60), (60, 200), 0, 10)
    cv2.line(pic, (200, 60), (200, 200), 0, 10)
    haze = pic.copy()
    cv2.line(haze, (60, 206), (60, 236), 249, 8)                       # three line widths of haze under the foot
    faint = haze.copy()
    cv2.line(faint, (200, 204), (200, 260), 238, 8)                    # a line drawn almost white, going on
    out = H.drawn(faint)
    assert not out[215:, 40:80].any()
    assert out[215:250, 190:210].any()
    assert not H.drawn(haze)[215:].any()


def _dots_of(ink, *paths):
    strokes, comp = R2._dots(ink, [np.array(p, float) for p in paths], list(range(len(paths))), 10.0)
    assert len(strokes) == len(comp)
    return [float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) for p in strokes]


def test_a_smeared_dot_is_one_touch_and_an_accent_stays_a_line():
    """Order 20826 (owner 2026-12-23): the dot under the "ọ" of "bọn" is a little long and was written as a dash."""
    letter = [[75, 90], [125, 90]]                                     # its own path, 50 long

    def page():
        ink = np.zeros((200, 200), np.uint8)
        cv2.circle(ink, (100, 90), 25, 255, 10)
        return ink
    under = page()
    cv2.line(under, (96, 145), (104, 145), 255, 10)                    # 1.9 line widths long, below it
    assert _dots_of(under, letter, [[92, 145], [108, 145]]) == [50.0, 5.0]
    over = page()
    cv2.line(over, (96, 40), (104, 40), 255, 10)                       # the same piece above it: a short accent
    assert _dots_of(over, letter, [[92, 40], [108, 40]]) == [50.0, 16.0]
    round_dot = page()
    cv2.circle(round_dot, (100, 40), 6, 255, -1)                       # a round one is a dot wherever it is
    assert _dots_of(round_dot, letter, [[95, 40], [105, 46]]) == [50.0, 5.0]


def test_small_print_beside_a_large_title_is_not_made_of_dots():
    """Order 20812: the line width is the title's, so a small "c" is no longer than a dot. Its shape tells."""
    ink = np.zeros((200, 200), np.uint8)
    cv2.ellipse(ink, (100, 100), (8, 8), 0, 50, 310, 255, 4)
    assert _dots_of(ink, [[105, 94], [92, 100], [105, 106]])[0] > 20


KW = {"tips": 1.5, "spur": 0.5, "corners": 2.5, "covered": 0.6, "no_back": 120.0, "unhook": True, "look": 1.3}


def _traced(ink, far=True):
    return [np.asarray(p, float) for p in v1.trace(ink, 7, 0.4, **KW, far=far)[0]]


def _off_straight(p):
    """How far a path strays from the straight way between its ends (pixels)."""
    d = (p[-1] - p[0]) / np.linalg.norm(p[-1] - p[0])
    return float(np.abs((p[:, 0] - p[0, 0]) * d[1] - (p[:, 1] - p[0, 1]) * d[0]).max())


def _letter_a(turn=0.0):
    """A bowl leaning on a stem 10 px wide, as in the "a" of order 20833; `turn` degrees aslant."""
    ink = np.zeros((420, 420), np.uint8)
    cv2.ellipse(ink, (178, 210), (52, 50), 0, 0, 360, 255, 10)
    cv2.line(ink, (236, 140), (236, 280), 255, 10)
    m = cv2.getRotationMatrix2D((210, 210), turn, 1.0)
    return ((cv2.warpAffine(ink, m, (420, 420)) > 127) * 255).astype(np.uint8)


def test_the_stem_of_an_a_is_one_straight_stroke():
    """Order 20833 (owner 2026-12-23): the bowl took the middle of the stem, which came out in three crooked pieces."""
    for turn in (0.0, 43.0):
        paths = _traced(_letter_a(turn))
        stems = [p for p in paths if np.linalg.norm(p[-1] - p[0]) > 125]
        assert len(stems) == 1, turn
        assert _off_straight(stems[0]) < 3.5, turn


def _feet(foot):
    """Five stems 45 degrees aslant, 12 px wide, the first one ending in `foot` (offsets from its end)."""
    ink = np.zeros((700, 700), np.uint8)
    stems = [np.array([[60.0 + 100 * k, 60.0], [260.0 + 100 * k, 260.0]]) for k in range(5)]
    stems[0] = np.vstack([stems[0], stems[0][-1] + np.array(foot, float)])
    for p in stems:
        cv2.polylines(ink, [p.astype(np.int32)], False, 255, 12)
    paths = [np.concatenate([v1._line(a, b)[:-1] for a, b in zip(p[:-1], p[1:])] + [p[-1:]]) for p in stems]
    sk = np.zeros_like(ink)
    for p in paths:
        cv2.polylines(sk, [np.round(p).astype(np.int32)], False, 1, 1)
    return paths, ink, sk


def test_a_foot_turned_back_goes_on_aslant_writing_and_a_tail_stays():
    """The "a" of order 20833: a short corner under the letter, at the foot of a stem 45 degrees off upright."""
    out, n = v1._unhook(*_feet([[-3, 12]]), 12.0)
    assert n == 1 and _off_straight(out[0]) < 1.0
    assert v1._unhook(*_feet([[12, -3]]), 12.0)[1] == 0                  # on to the next letter: the hand's own tail
    assert v1._unhook(*_feet([[0, 40]]), 12.0)[1] == 0                  # it goes somewhere


def test_a_tick_on_the_side_of_a_line_in_short_pieces_is_seen():
    """The "g" of "Ngủ", order 20833: the blot where the thick part of the bowl begins. The piece of line beside it was
    four pixels long and pointed anywhere, so the tick was taken for the beginning of a stroke."""
    def bumps(tick, far):
        pts = [np.array([[0.0, 60], [0, 30], [0, 0]]), np.array([[0.0, 0], [-3, -2]]),
               np.array([[-3.0, -2], [-3, -30], [-3, -60]]), np.array([[0.0, 0], [tick, 0]])]
        edges = [v1._Edge(v1._line(p[0], p[-1]), a, b) for p, (a, b) in zip(pts, ((0, 1), (1, 2), (2, 3), (1, 4)))]
        ends = {0: [(0, 0)], 1: [(0, 1), (1, 0), (3, 0)], 2: [(1, 1), (2, 0)], 3: [(2, 1)], 4: [(3, 1)]}
        return v1._prune_bumps(edges, ends, set(), 12.0, 15, far)
    assert bumps(7.0, 0.0) == 0 and bumps(7.0, 10.0) == 1
    assert bumps(10.0, 10.0) == 0                                       # as long as the top of an "n": written


def test_the_two_halves_of_a_nicked_bowl_are_joined_and_two_letters_are_not():
    sk = np.zeros((200, 200), np.uint8)
    sk[100, 20:180] = 1
    meets = [np.array([20.0, 100.0]), np.array([180.0, 100.0])]
    left, right = np.array([[20.0, 100.0], [92.0, 100.0]]), np.array([[180.0, 100.0], [104.0, 100.0]])
    out, n = v1._close_gaps([left, right], sk, meets, 10.0)
    assert n == 1 and len(out) == 1
    assert v1._close_gaps([left, right], sk, meets[:1], 10.0)[1] == 0   # one of them comes from no junction
    apart = sk.copy()
    apart[100, 95:101] = 0                                              # two pieces of ink
    assert v1._close_gaps([left, right], apart, meets, 10.0)[1] == 0


def _inked(width, *lines):
    ink = np.zeros((300, 300), np.uint8)
    for p in lines:
        cv2.polylines(ink, [np.asarray(p, np.int32)], False, 255, width)
    return ink


def _nearest(paths, x, y):
    return min(float(np.hypot(*(v1._line(a, b) - (x, y)).T).min()) for p in paths for a, b in zip(p[:-1], p[1:]))


def test_a_hat_keeps_its_point_and_a_round_foot_stays_round():
    """Orders 20867 to 20869 (2026-12-24): every "^" was written as a flat bar."""
    ink = _inked(12, [(100, 140), (150, 100), (200, 140)])
    flat = np.array([[100.0, 140], [138, 112], [150, 109], [162, 112], [200, 140]])
    out, n = v1._fill_out([flat], ink, 12.0)
    assert n == 1 and len(out) == 1 and _nearest([flat], 150, 97) > 11 and _nearest(out, 150, 97) < 7
    t = np.linspace(0, np.pi, 40)
    foot = np.concatenate([[[120.0, 60]], np.c_[150 - 30 * np.cos(t), 150 + 30 * np.sin(t)], [[180.0, 60]]])
    same, n = v1._fill_out([foot], _inked(12, foot), 12.0)
    assert n == 0 and np.allclose(same[0], foot)


def test_the_bare_half_of_a_bar_is_drawn_and_a_wedge_between_two_lines_is_not():
    ink = _inked(10, [(150, 50), (150, 200)], [(125, 100), (175, 100)])
    stem, half = np.array([[150.0, 50], [150, 200]]), np.array([[125.0, 100], [150, 100]])
    out, n = v1._fill_out([stem, half], ink, 10.0)
    assert n == 1 and _nearest(out, 174, 100) < 2
    a, b = np.array([[150.0, 40], [150, 220]]), np.array([[150.0, 160], [200, 60]])
    wedge = _inked(10, a, b)
    cv2.fillPoly(wedge, [np.array([[150, 160], [176, 108], [150, 108]], np.int32)], 255)
    out, _ = v1._fill_out([a, b], wedge, 10.0)
    assert np.allclose(out[0], a) and np.allclose(out[1], b)


def test_a_closed_ring_gets_no_corner_where_it_closes():
    """The "o" of "ông", order 20867: the blot where it closes made a corner of its round top."""
    t = np.linspace(0, 2 * np.pi, 80) - 2.0
    ring = np.c_[150 + 40 * np.cos(t), 150 + 40 * np.sin(t)]
    ink = _inked(12, ring)
    cv2.circle(ink, (int(ring[6][0]), int(ring[6][1]) - 7), 9, 255, -1)
    out, _ = v1._fill_out([ring], ink, 12.0)
    assert np.allclose(out[0], ring)


def test_a_slant_runs_straight_into_the_stem():
    """The "N" of order 20867: its slant left the stem well below the top it was written from."""
    stem = np.array([[100.0, 40], [100, 240]])
    way = np.array([180.0, 220]) - (100, 60)
    ink = _inked(14, stem, [(100, 60), (180, 220)])
    bent = np.array([[100.0, 92], [112, 94], [180, 220]])
    bent[1] = np.array([100.0, 60]) + way * 0.2
    out, n = v1._straight_joins([stem, bent], ink, 14.0)
    assert n == 1 and abs(float(out[1][0][1]) - 60) < 5
    level = np.array([[100.0, 140], [180, 140]])
    assert v1._straight_joins([stem, level], _inked(14, stem, level), 14.0)[1] == 0


def test_a_small_dot_in_the_colour_of_the_paper_edge_is_kept_and_red_print_is_not():
    """The dot of the "i" in "ai", order 20869: on green paper a photo gives so small a piece the paper's colour."""
    page = np.full((300, 400, 3), (120, 205, 130), np.uint8)
    ink = np.zeros((300, 400), np.uint8)
    for x in range(40, 360, 40):
        cv2.line(ink, (x, 60), (x, 200), 255, 6)
    page[ink > 0] = (40, 40, 40)
    dot, red = np.zeros_like(ink), np.zeros_like(ink)
    cv2.circle(dot, (60, 40), 4, 255, -1)
    cv2.circle(red, (300, 250), 4, 255, -1)
    page[dot > 0], page[red > 0] = (70, 150, 78), (40, 40, 220)
    gone = R2._off_colour(ink | dot | red, page)
    assert not (gone & dot).any() and (gone & red).any() and not (gone & ink).any()


def test_a_round_dot_of_the_ai_picture_is_kept_on_the_map():
    lines = np.zeros((120, 200), np.uint8)
    cv2.line(lines, (20, 90), (180, 90), 255, 5)
    cv2.rectangle(lines, (100, 40), (101, 41), 255, -1)
    out = H._on_map(255 - lines, 5.0)
    assert np.asarray(out[0] if isinstance(out, tuple) else out)[38:44, 98:104].any()


def test_an_accent_goes_to_the_word_below_it_not_to_the_tail_above_it():
    """Order 20871 (2026-12-24): the "~" of "vẫn" was given to "lý" on the line above, whose "y" hangs down beside it. A dot right
    under the letters of the upper word stays with that word."""
    from app.services.stroke_ai import recovery as V

    def bar(x0, x1, y):
        return np.array([[x, y] for x in np.linspace(x0, x1, 12)], float)

    def stem(x, y0, y1):
        return np.array([[x, y] for y in np.linspace(y0, y1, 12)], float)

    upper = [stem(x, 40, 100) for x in (20, 35, 50, 65)] + [stem(80, 40, 160)]                       # 0-4, the last with a tail
    lower = [stem(x, 200, 260) for x in (60, 75, 90, 105)]                                           # 5-8
    tilde, dot = bar(84, 100, 168), bar(30, 34, 110)                                                 # 9, 10
    for order in (V._reading_order(upper + lower + [tilde, dot], [1] * 5 + [2] * 4 + [3, 4]),
                  R2._writing_order(upper + lower + [tilde, dot], [1] * 5 + [2] * 4 + [3, 4])):
        word = {i: w for i, _, w in order}
        assert word[9] == word[5] and word[10] == word[0] and word[0] != word[5]
