"""The product's ink laid on the customer's original (FR-49): the writing is matched, whichever way the photo was taken."""
import cv2
import numpy as np
import pytest
from sqlalchemy import text

from app.core.errors import AppError
from app.db.session import get_engine
from app.services import photo_overlay as so, quality_eval as qe
from app.services.stroke_ai import physical_mark, text_to_stroke as tts
from app.services.stroke_ai.trajectory import Page
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import cust, policy, staff, store, wcat  # noqa: F401
from tests.test_quality_eval import photo

TEXT = "Ân oán giang hồ nuôi ta lớn, tình người phụ bạc dạy ta khôn"
PAGE = tts.compose_text(TEXT, font_name="futural", paper_size="A5", font_size_mm=9.0, seed=1)[0]


def _photo(page=PAGE, **kw) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(photo(page, **kw), np.uint8), cv2.IMREAD_COLOR)


def _fits(img: np.ndarray, turn: int | None = None, at_least: float = 0.85) -> None:
    _, plan = qe.sketch_masks(PAGE, 0.5)
    fit = so.register(img, plan, (PAGE.width_mm, PAGE.height_mm))
    assert fit is not None and fit.score >= at_least
    assert turn is None or fit.turn == turn


@pytest.mark.parametrize("rot90", [0, 1, 2, 3])
def test_the_photo_may_be_taken_any_way_round(rot90):
    _fits(_photo(rot90=rot90))


def test_a_photo_cropped_inside_the_sheet_still_matches():
    """The owner's case, 2026-12-24: no four corners, and the outline alone read the sheet turned by 90 degrees."""
    img = _photo(paper=(40, 40, 220), skew=0.3, fill=0.95)
    h, w = img.shape[:2]
    cut = img[int(0.10 * h):int(0.80 * h), int(0.14 * w):int(0.88 * w)]
    _fits(cut)
    _fits(cv2.rotate(cut, cv2.ROTATE_90_CLOCKWISE))


def _original(page=PAGE, ruled=False, **kw) -> bytes:
    """What the customer sent: pencil-blue ink on a sheet of their own, ruled or not."""
    img = _photo(page, ink="#2f4fb0", noise=3.0, **kw)
    if ruled:
        rows = np.arange(0, img.shape[0], 34)
        img[np.concatenate([rows, rows[:-1] + 1])] = (img[np.concatenate([rows, rows[:-1] + 1])] * 0.7).astype(np.uint8)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()


@pytest.mark.parametrize("kw", [{}, {"paper": (90, 200, 120)}, {"ruled": True}])
def test_the_original_stays_as_sent_and_the_products_ink_lies_on_its_writing(kw):
    raw = _original(**kw)
    made = so.Product(photo(PAGE, paper=(40, 40, 220), rot90=1), PAGE).on(raw)
    assert made is not None
    before = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR).astype(int)
    after = cv2.imdecode(np.frombuffer(made.jpeg, np.uint8), cv2.IMREAD_COLOR).astype(int)
    assert before.shape == after.shape                                                # not turned, cropped or flattened
    drawn = np.abs(after - before).max(2) > 50
    assert drawn.sum() > 1500 and drawn.mean() < 0.04                                 # the product's ink, and nothing else
    # where the ink is: much darker than the paper around it, read from the same sheet before it was ruled
    gray = cv2.imdecode(np.frombuffer(_original(**{**kw, "ruled": False}), np.uint8), cv2.IMREAD_GRAYSCALE)
    ink = cv2.dilate((gray < 0.6 * cv2.dilate(gray, np.ones((41, 41), np.uint8))).astype(np.uint8), np.ones((7, 7), np.uint8))
    assert ink.mean() < 0.12
    assert (drawn & (ink > 0)).sum() / drawn.sum() > 0.85


def test_a_stroke_lost_on_the_way_is_left_uncovered_on_the_original():
    kept = Page(PAGE.paper_size, PAGE.strokes[: len(PAGE.strokes) * 4 // 5])          # the sketch lost the last letters, the product too
    raw = _original()
    made = so.Product(photo(kept), kept).on(raw)
    before = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR).astype(int)
    after = cv2.imdecode(np.frombuffer(made.jpeg, np.uint8), cv2.IMREAD_COLOR).astype(int)
    drawn = cv2.dilate((np.abs(after - before).max(2) > 50).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    ink = (before[..., 0] - before[..., 2] > 60) & (before[..., 2] < 120)
    assert 0.08 < (ink & ~drawn).sum() / ink.sum() < 0.4


def _without(*lost: int) -> Page:
    return Page(PAGE.paper_size, [s for i, s in enumerate(PAGE.strokes) if i not in lost])


@pytest.mark.parametrize("kw", [{}, {"ruled": True}, {"paper": (90, 200, 120)}])
def test_the_same_writing_passes(kw):
    d = so.Product(photo(PAGE, paper=(40, 40, 220)), PAGE).on(_original(**kw)).difference
    assert (d.verdict, d.reasons, d.missing, d.extra) == ("PASS", [], [], [])


@pytest.mark.parametrize("lost", [11, 14, 60])                                        # an accent, the dot of an "i", the horn of a "ư"
def test_one_small_mark_lost_is_enough_to_look_again(lost):
    d = so.Product(photo(_without(lost)), PAGE).on(_original()).difference
    assert (d.verdict, d.reasons, len(d.missing)) == ("NEEDS_REVIEW", ["MISSING"], 1)


def test_much_lost_fails_and_what_the_customer_never_wrote_is_extra():
    d = so.Product(photo(_without(*range(10, 26))), PAGE).on(_original()).difference
    assert d.verdict == "FAIL" and d.missing_pct > so.RULES["fail_missing_pct"] and not d.extra
    d = so.Product(photo(PAGE), PAGE).on(_original(_without(*range(10, 14)))).difference
    assert (d.verdict, d.reasons) == ("NEEDS_REVIEW", ["EXTRA"]) and 0 < d.extra_pct < so.RULES["fail_extra_pct"]


PALE = range(10, 14)


def _pale_original(strength: float, squared: float = 1.0) -> bytes:
    """The strokes PALE are thinner on ink: `strength` of the way from the paper to the ink. `squared`: brightness of a
    printed grid (1: none)."""
    full, bare = (cv2.imdecode(np.frombuffer(_original(p), np.uint8), cv2.IMREAD_COLOR).astype(np.float32)
                  for p in (PAGE, _without(*PALE)))
    img = bare + strength * (full - bare)
    for at in range(0, img.shape[0], 34):
        img[at:at + 2] *= squared
    for at in range(0, img.shape[1], 34):
        img[:, at:at + 2] *= squared
    return cv2.imencode(".jpg", np.clip(img, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()


@pytest.mark.parametrize("squared", [1.0, 0.95, 0.87])
def test_a_pale_stroke_of_the_original_is_not_extra_but_a_stroke_it_lacks_is(squared):
    """Owner 2026-12-24: the thin, pale arches of an "h" and an "n" were ringed though the robot wrote them rightly."""
    product = so.Product(photo(PAGE), PAGE)
    d = product.on(_pale_original(0.25, squared)).difference
    assert (d.verdict, d.reasons) == ("PASS", [])
    d = product.on(_pale_original(0.0, squared)).difference                          # nothing there but paper and its grid
    assert d.reasons == ["EXTRA"] and d.extra_pct > 0


def test_a_pale_stroke_the_product_lacks_is_not_reported_missing():
    """Too pale to be sure of: a stain would read the same. The technician sees it uncovered in the picture."""
    d = so.Product(photo(_without(*PALE)), PAGE).on(_pale_original(0.25)).difference
    assert "MISSING" not in d.reasons


def test_an_unclear_original_gets_no_verdict(monkeypatch):
    monkeypatch.setattr(so, "CLEAR_ORIGINAL", 1.1)
    for page in (PAGE, _without(*range(10, 26))):
        d = so.Product(photo(page), PAGE).on(_original()).difference
        assert d.verdict == "NEEDS_REVIEW" and d.reasons[-1] == "ORIGINAL_UNCLEAR"


def test_the_line_at_the_foot_of_the_sheet_is_not_laid_on_the_original():
    marked = Page(PAGE.paper_size, list(PAGE.strokes))
    physical_mark.apply([marked], physical_mark.new_code())
    plain = so.Product(photo(PAGE), PAGE).on(_original())
    made = so.Product(photo(marked), marked).on(_original())
    a, b = (cv2.imdecode(np.frombuffer(m.jpeg, np.uint8), cv2.IMREAD_COLOR).astype(int) for m in (plain, made))
    h = a.shape[0]
    assert (np.abs(a - b)[int(0.75 * h):].max(2) > 60).sum() < 50


def test_another_writing_or_no_writing_is_refused():
    other = tts.compose_text("Kính gửi quý khách hàng, xin cảm ơn đã đặt viết", font_name="futural", paper_size="A5", font_size_mm=9.0, seed=1)[0]
    for jpeg in (photo(other), photo(Page(PAGE.paper_size, PAGE.strokes[:1]))):
        with pytest.raises(AppError) as e:
            so.Product(jpeg, PAGE)
        assert e.value.code == "WRITING_NOT_MATCHED"
    assert so.Product(photo(PAGE), PAGE).on(_original(other)) is None


def test_api_lays_the_product_on_the_matching_original_and_keeps_no_result(client, cust, staff, mgr, wcat, robot, tech, store):
    from tests.test_api_orders import _sql
    from tests.test_api_photos_acceptance import T, _add, _err, _written
    from tests.test_quality_eval import _user_tech, tts_pages
    oid, jid = _written(client, cust, staff, mgr, wcat, robot, tech)
    page = tts_pages(store.objects[_sql("select package_uri from production_jobs where id=:j", j=jid)])[0]
    ph, _ = _add(client, tech, store, jid, "OVERALL", data=photo(page, rot90=1))
    url = f"{T}/jobs/{jid}/photos/{ph['id']}/overlay"
    assert _err(client.post(url, headers=tech[0], json={})) == "NO_ORIGINAL_IMAGE"                # a typed order
    for n, data in enumerate((_original(PAGE), cv2.imencode(".jpg", _photo(page, ink="#2f4fb0"))[1].tobytes())):
        store.put(f"orders/{oid}/original{n}.jpg", data)
        with get_engine().begin() as con:
            con.execute(text("insert into order_inputs (order_id, kind, sort_order, file_url, mime_type) "
                             "values (:o, 'ORIGINAL_IMAGE', :n, :f, 'image/jpeg')"), {"o": oid, "n": n, "f": f"orders/{oid}/original{n}.jpg"})
    r = client.post(url, headers=tech[0], json={})
    assert r.status_code == 200, r.text
    second = _sql("select max(id) from order_inputs where order_id=:o", o=oid)
    assert r.json()["input_id"] == second and r.json()["product_color"].startswith("#")           # the one with this writing
    result = r.json()["result"]
    assert result["verdict"] == "PASS" and result["missing_places"] == result["extra_places"] == 0 and result["fail_missing_pct"] == 10
    assert any(k.endswith("_original_p1.jpg") for k in store.objects)
    assert _sql("select count(*) from quality_evaluations where job_id=:j", j=jid) == 0
    assert _err(client.post(url, headers=tech[0], json={"page": 3})) == "PAGE_OUT_OF_RANGE"
    assert client.post(url, headers=_user_tech(client)[0], json={}).status_code == 404            # BR-19
