"""Staff sketch editor background (2026-11-29): the customer's photo placed on the page where the OT-1 v2 engine puts it,
so every stroke of the generated sketch lies on the photo's ink."""
import cv2
import numpy as np

from app.services.stroke_ai import backdrop, recovery_v2 as R2
from tests.test_api_orders import API
from tests.test_api_workshop import W, _err, cust, policy, staff, store, wcat  # noqa: F401
from tests.test_u4_regions import _ot1, _scan


def _dark_share(jpg: bytes, page, px_per_mm: float) -> float:
    """Share of the strokes' points that fall on dark pixels of the background (pen ink), with 1 px of slack."""
    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_GRAYSCALE)
    img = cv2.erode(img, np.ones((3, 3), np.uint8))                  # darkest pixel around each point
    pts = [p for st in page.strokes for p in st.points]
    dark = sum(1 for x, y in pts if img[min(int(y * px_per_mm), img.shape[0] - 1), min(int(x * px_per_mm), img.shape[1] - 1)] < 128)
    return dark / len(pts)


def test_backdrop_puts_the_ink_under_the_strokes_of_the_v2_engine():
    data = _scan()
    page, _, _ = R2.recover_page(data, paper_size="A4")
    jpg = backdrop.page_backdrop(data, paper_size="A4")
    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert img.shape == (round(297 * backdrop.PX_PER_MM), round(210 * backdrop.PX_PER_MM))
    assert _dark_share(jpg, page, backdrop.PX_PER_MM) > 0.9


def test_backdrop_follows_the_rotation_of_the_photo():
    data = _scan()
    page, _, _ = R2.recover_page(data, paper_size="A5", rotation_deg=90)
    jpg = backdrop.page_backdrop(data, paper_size="A5", rotation_deg=90)
    assert _dark_share(jpg, page, backdrop.PX_PER_MM) > 0.9


def test_staff_get_one_background_per_photo_and_it_is_kept(client, cust, staff, wcat, store):
    sh, _ = staff
    oid, _ = _ot1(client, cust, staff, wcat, store)
    r = client.get(f"{W}/orders/{oid}/sketch-backdrops", headers=sh, params={"paper_size": "A4"})
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1 and rows[0]["page"] == 1 and rows[0]["url"] and rows[0]["error"] is None
    again = client.get(f"{W}/orders/{oid}/sketch-backdrops", headers=sh, params={"paper_size": "A4"}).json()
    assert again[0]["url"]                                             # second call reads the stored picture
    assert client.get(f"{W}/orders/{oid}/sketch-backdrops", headers=sh,
                      params={"paper_size": "B5"}).status_code == 422


def test_no_background_for_an_order_without_photos(client, cust, staff, wcat, store):
    sh, _ = staff
    oid = client.post(f"{API}/orders", headers=cust, json={"order_type": "OT3_TEMPLATE"}).json()["id"]
    r = client.get(f"{W}/orders/{oid}/sketch-backdrops", headers=sh, params={"paper_size": "A4"})
    assert r.status_code in (404, 409), r.text                          # a draft is not the workshop's; never a picture
    if r.status_code == 409:
        assert _err(r) == "BACKDROP_NOT_AVAILABLE"
