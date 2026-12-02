"""Photo gate for OT-1 (owner 2026-12-01): a photo the recovery cannot restore faithfully is refused at the order step, so
the Staff only judge what the system cannot see. Limits measured in docs/benchmarks/OT1_PHOTO_GATE_2026-12-01.md; the
pages here are drawn (no files)."""
import cv2
import numpy as np
import pytest

from app.services import photo_gate
from app.services.admin_system import SPECS
from app.services.handwriting_image import GATE_CODES, analyze_image
from tests.test_api_orders import API, _materials, _new, _upload, catalog, cust, storage  # noqa: F401 (fixtures)


def _page(w: int = 1400, h: int = 1000) -> np.ndarray:
    img = np.full((h, w), 240, np.uint8)
    for i, line in enumerate(("Thu gui ban than men", "Chuc mung nam moi an khang", "Xuong net viet tay robot",
                              "hen gap lai ban nhe")):
        cv2.putText(img, line, (60, 140 + i * 190), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 2.6, 30, 4, cv2.LINE_AA)
    return img


def _jpg(img: np.ndarray, q: int = 92) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


def _png(img: np.ndarray) -> bytes:
    return cv2.imencode(".png", img)[1].tobytes()


def _gate(data: bytes) -> tuple[str, ...]:
    return analyze_image(data).gate_issues


def test_a_clear_photo_passes_also_when_large_dark_or_ordinarily_compressed():
    """Soft edges of a large photo, a dark photo and a chat-app JPEG are not reasons to refuse (all restore well)."""
    p = _page()
    assert _gate(_jpg(p)) == ()
    assert _gate(_jpg(cv2.resize(p, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC))) == ()   # measured F1 97 at 3x
    assert _gate(_jpg((p * 0.3).astype(np.uint8))) == ()
    assert _gate(_jpg(p, 40)) == ()


def test_each_damage_is_named():
    p = _page()
    assert _gate(_jpg(cv2.GaussianBlur(p, (31, 31), 0))) == ("TOO_BLURRY",)
    shake = np.zeros((21, 21), np.float32)
    shake[10, :] = 1 / 21                                                     # the camera moved sideways
    assert "MOTION_BLUR" in _gate(_jpg(cv2.filter2D(p, -1, shake)))
    small = cv2.resize(p, None, fx=0.15, fy=0.15, interpolation=cv2.INTER_AREA)
    assert _gate(_jpg(small)) == ("TOO_SMALL",)
    blocks = cv2.resize(cv2.resize(p, None, fx=0.125, fy=0.125, interpolation=cv2.INTER_AREA), (1400, 1000),
                        interpolation=cv2.INTER_NEAREST)                      # a small photo enlarged block by block
    assert "PIXELATED" in _gate(_png(blocks))
    assert _gate(_jpg(np.full((1000, 1400), 240, np.uint8))) == ("NO_WRITING",)   # only that: a blank page has no edges


def test_the_gate_stops_the_order_only_when_enforced():
    a = analyze_image(_jpg(cv2.GaussianBlur(_page(), (31, 31), 0)))
    assert a.as_quality_result()["blocking"] == [] and a.as_quality_result()["gate_issues"] == ["TOO_BLURRY"]
    q = a.as_quality_result(enforce=True)
    assert q["blocking"] == ["TOO_BLURRY"] and q["gate_method"] == "photo-gate-v1"
    assert set(q["gate_signals"]) == {"short_side_px", "sharpness_norm", "direction_balance", "repeat_share"}
    assert set(a.gate_issues) <= set(GATE_CODES)
    assert SPECS[photo_gate.SETTING].default is True


def test_problems_name_the_photo_and_the_reasons():
    found = photo_gate.problems([(1, {"blocking": []}), (2, {"blocking": ["TOO_SMALL", "TOO_BLURRY"]}), (3, None)])
    assert len(found) == 1
    p = found[0]
    assert p["code"] == "PHOTO_UNUSABLE" and p["photo"] == 2 and p["reasons"] == ["TOO_SMALL", "TOO_BLURRY"]
    assert "Ảnh 2" in p["message"] and "quá nhỏ" in p["message"] and "quá mờ" in p["message"]


# ---- the order step (real API, local DB, in-memory storage) ---------------------------------------------------------
@pytest.fixture
def gate_on(monkeypatch):
    monkeypatch.setattr(photo_gate, "enforced", lambda catalog: True)


def _submit(client, h, oid):
    return client.post(f"{API}/orders/{oid}/submit", headers=h, json={"terms_accepted": True, "confirm_right_to_use": True})


def test_the_assistant_reads_the_reasons_in_words_not_only_the_codes():
    q = analyze_image(_jpg(cv2.GaussianBlur(_page(), (41, 41), 0))).as_quality_result(enforce=True)
    seen = photo_gate.for_assistant(q)
    assert seen["blocking"] and seen["blocking_reasons"] == [photo_gate.REASONS_VI[c] for c in seen["blocking"]]
    assert "gate_signals" not in seen
    ok = photo_gate.for_assistant(analyze_image(_jpg(_page())).as_quality_result(enforce=True))
    assert "blocking_reasons" not in ok
    assert photo_gate.for_assistant(None) == {}


def test_a_refused_photo_stops_the_order_and_its_restoration(client, cust, catalog, storage, gate_on):
    oid = _new(client, cust, "OT1_COPY_RESTORE")["id"]
    _materials(client, cust, oid, catalog)
    r, bad_id = _upload(client, cust, oid, storage, _jpg(cv2.GaussianBlur(_page(), (31, 31), 0)), mime="image/jpeg")
    assert r.status_code == 200, r.text
    q = r.json()["quality_result"]
    assert q["blocking"] == ["TOO_BLURRY"] and r.json()["is_quality_warning"] is True     # kept, so it can be shown
    r = _submit(client, cust, oid)
    assert r.status_code == 422 and r.json()["error"]["code"] == "ORDER_INCOMPLETE"
    p = next(x for x in r.json()["error"]["details"] if x.get("code") == "PHOTO_UNUSABLE")
    assert p["photo"] == 1 and p["reasons"] == ["TOO_BLURRY"]
    r = client.post(f"{API}/orders/{oid}/sketch/generate", headers=cust, json={"discard_edits": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PHOTO_UNUSABLE"          # no restoration to look usable
    # another, clear photo instead: the order goes
    assert client.delete(f"{API}/orders/{oid}/inputs/{bad_id}", headers=cust).status_code == 204
    r, _ = _upload(client, cust, oid, storage, _jpg(_page()), mime="image/jpeg")
    assert r.json()["quality_result"]["blocking"] == []
    r = _submit(client, cust, oid)
    assert r.status_code == 200, r.text


def test_with_the_gate_off_the_reasons_are_measured_but_nothing_is_refused(client, cust, catalog, storage, monkeypatch):
    monkeypatch.setattr(photo_gate, "enforced", lambda catalog: False)
    oid = _new(client, cust, "OT1_COPY_RESTORE")["id"]
    _materials(client, cust, oid, catalog)
    r, _ = _upload(client, cust, oid, storage, _jpg(cv2.GaussianBlur(_page(), (31, 31), 0)), mime="image/jpeg")
    q = r.json()["quality_result"]
    assert q["blocking"] == [] and q["gate_issues"] == ["TOO_BLURRY"]
    assert _submit(client, cust, oid).status_code == 200
