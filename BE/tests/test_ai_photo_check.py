"""AI check of photos (owner 2026-12-03): the customer's photos on a draft order and the technician's photos of a written
sheet. The AI is a scripted reader here: what these tests show is what the server does with an answer (consent, switches,
cap, what is kept, the comparisons), never how well a real model judges a photo; that has not been measured."""
import json

import pytest

from app.services import photo_ai, quality_ai, text_check
from app.services.ai import htr, photo_check
from tests.test_api_orders import API, _png, _sql
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import _err, cust, policy, staff, store, wcat  # noqa: F401


class Reader:
    """A provider that answers `answer` (a dict is sent as JSON) and remembers the instruction it got."""

    def __init__(self, answer, name="gemini"):
        self.name, self.model, self.answer, self.prompts = name, f"{name}-test", answer, []

    def read(self, jpeg, prompt=htr.PROMPT):
        assert jpeg[:2] == b"\xff\xd8"
        self.prompts.append(prompt)
        text = self.answer if isinstance(self.answer, str) else "```json\n" + json.dumps(self.answer, ensure_ascii=False) + "\n```"
        return htr.Transcript(self.name, self.model, text, "STOP", 900, 40)


@pytest.fixture
def ai(monkeypatch):
    # The AI's clean picture (ot1_ai_ink_enabled) is off: these tests are about the reading, and no image model is called.
    env = {"settings": {"photo_ai_check_enabled": True, "qc_ai_enabled": True, "htr_daily_pages": 1000,
                        "ot1_ai_ink_enabled": False},
           "readers": [Reader({"issues": ["glare", "UNKNOWN"], "transcript": "Hôm nay trời đẹp"})]}
    monkeypatch.setattr(photo_ai.PhotoAiService, "setting", lambda self, k: env["settings"][k])
    monkeypatch.setattr(quality_ai.QualityAiService, "setting", lambda self, k: env["settings"][k])
    monkeypatch.setattr(htr, "configured_readers", lambda: env["readers"])
    return env


# ---- the comparisons (plain code) ----------------------------------------------------------------------------------------
def test_a_sample_is_measured_by_base_letters_and_marks_and_capitals_apart():
    got = text_check.missing_in_sample("Hôm nay trời đẹp", "Chúc mừng năm mới")
    assert got["letters"] == ["c", "g", "h", "u"] and got["capitals"] == ["C"]       # "H" is no "h"
    assert got["marks"] == ["breve", "acute"] and got["mark_texts"] == ["dấu trăng (ă)", "dấu sắc"] and not got["complete"]
    assert text_check.missing_in_sample("ơi mẹ cha", "mẹ ơi")["complete"] is True    # ơ = o + horn, ẹ = e + dot below
    assert text_check.missing_in_sample("đi [?]", "đi")["complete"] is True           # đ is a letter of its own; [?] is no text


def test_the_written_text_is_compared_word_by_word_and_unread_words_are_not_mistakes():
    d = text_check.differences("Chúc mừng năm mới an khang", "Chúc mưng năm [?] an khang thịnh")
    assert d["differences"] == [{"kind": "DIACRITIC", "at_word": 2, "expected": "mừng", "read": "mưng"},
                                {"kind": "EXTRA", "at_word": 7, "expected": None, "read": "thịnh"}]
    assert d["words_unread"] == 1 and d["words_read"] == 6 and not d["matches"]
    d = text_check.differences("Kính gửi quý khách", "Kính gửi khách")
    assert d["differences"] == [{"kind": "MISSING", "at_word": 3, "expected": "quý", "read": None}]
    assert text_check.differences("Kính gửi quý khách.", "kính gửi, quý khách")["matches"] is True     # case and punctuation


def test_an_answer_that_is_not_the_json_asked_for_claims_nothing():
    r = photo_check.check(b"\xff\xd8x", [Reader("Ảnh này đẹp, chữ là: xin chào")], photo_check.CUSTOMER_PROMPT)
    assert r.status == "UNREADABLE_ANSWER" and r.issues == [] and r.transcript is None and r.provider == "gemini"
    r = photo_check.check(b"\xff\xd8x", [Reader({"issues": ["BLURRY", "made-up"], "view": "SIDEWAYS", "transcript": " a "})],
                          photo_check.QC_PROMPT)
    assert r.status == "CHECKED" and r.issues == ["BLURRY"] and r.view is None and r.transcript == "a"
    assert r.summary()["issue_texts"] == ["Ảnh bị mờ hoặc rung, nét chữ không rõ."] and "Chỉ để tham khảo" in r.summary()["advisory"]


# ---- the customer's photo: checked by itself on upload, with the box ticked -----------------------------------------------
def _confirm(client, cust, oid, store, data, kind="ORIGINAL_IMAGE", consent=True):
    r = client.post(f"{API}/orders/{oid}/inputs/upload-url", headers=cust,
                    json={"kind": kind, "mime_type": "image/png", "size_bytes": len(data)})
    assert r.status_code == 201, r.text
    body = r.json()
    store.put(body["upload_url"].removeprefix("memory://"), data)
    r = client.post(f"{API}/orders/{oid}/inputs/{body['input_id']}/confirm", headers=cust,
                    json={"ai_consent": True} if consent else None)
    assert r.status_code == 200, r.text
    return r.json()


def _ot2(client, cust, store, wcat, text="Chúc mừng năm mới", consent=True):
    oid = client.post(f"{API}/orders", headers=cust, json={"order_type": "OT2_LEARNED_STYLE"}).json()["id"]
    assert client.patch(f"{API}/orders/{oid}", headers=cust, json={
        "paper_type_id": wcat["paper"], "pen_type_id": wcat["gel"], "ink_color_id": wcat["gel_ink"]}).status_code == 200
    photo = _confirm(client, cust, oid, store, _png(), kind="HANDWRITING_SAMPLE", consent=consent)
    assert client.put(f"{API}/orders/{oid}/inputs/text", headers=cust, json={"text_content": text}).status_code == 200
    return oid, photo


def _dark_png() -> bytes:
    import cv2
    import numpy as np
    img = np.full((900, 1200), 40, np.uint8)
    cv2.putText(img, "Net Viet Nam", (60, 200), cv2.FONT_HERSHEY_SIMPLEX, 2.4, 10, 4, cv2.LINE_AA)
    return cv2.imencode(".png", img)[1].tobytes()


def test_the_upload_area_says_who_gets_the_photo_before_the_box_is_ticked(client, cust, ai):
    out = client.get(f"{API}/orders/ai-photo-check/info", headers=cust).json()
    assert out["enabled"] and out["available"] and out["providers"] == ["gemini"] and "Google (Gemini)" in out["consent_text"]
    ai["settings"]["photo_ai_check_enabled"] = False
    assert client.get(f"{API}/orders/ai-photo-check/info", headers=cust).json()["available"] is False


def test_a_sample_is_checked_on_upload_and_says_what_the_text_needs(client, cust, store, wcat, ai):
    oid, photo = _ot2(client, cust, store, wcat)
    q = photo["quality_result"]
    assert q["ai"]["status"] == "CHECKED" and q["ai"]["issues"] == ["GLARE"] and q["ai_consent"] is True
    assert q["ai"]["issue_texts"] == ["Ảnh bị lóa hoặc phản chiếu ánh sáng, che mất một phần nét chữ."]
    assert q["ai_blocking"] == []                     # the system did not find the photo too bright: a warning only
    assert ai["readers"][0].prompts == [photo_check.CUSTOMER_PROMPT]
    url = f"{API}/orders/{oid}/inputs/{photo['id']}/ai-check"
    out = client.get(url, headers=cust).json()
    assert out["sample"]["letters"] == ["c", "g", "h", "u"] and out["sample"]["capitals"] == ["C"]
    row = _sql("select status || '|' || provider || '|' || (consent_text = :c)::text from htr_readings where input_id=:i",
               i=photo["id"], c=out["consent_text"])
    assert row == "READ|gemini|true"
    assert _sql("select count(*) from audit_logs where action='AI_PHOTO_CHECK' and entity_id=:o", o=oid) == 1
    # the text changes: what is missing follows it, without asking the AI again
    assert client.put(f"{API}/orders/{oid}/inputs/text", headers=cust, json={"text_content": "nay đẹp"}).status_code == 200
    assert client.get(url, headers=cust).json()["sample"]["complete"] is True and len(ai["readers"][0].prompts) == 1
    # turned: looked at again, by itself (the customer agreed for this photo)
    r = client.patch(f"{API}/orders/{oid}/inputs/{photo['id']}", headers=cust, json={"rotation_deg": 90})
    assert r.status_code == 200 and r.json()["quality_result"]["ai"]["status"] == "CHECKED" and len(ai["readers"][0].prompts) == 2
    from tests.conftest import auth
    assert client.get(url, headers=auth(client, "CUSTOMER")).status_code == 404


def test_without_the_box_ticked_nothing_goes_to_the_ai(client, cust, store, wcat, ai):
    _, photo = _ot2(client, cust, store, wcat, consent=False)
    assert "ai" not in photo["quality_result"] and ai["readers"][0].prompts == []
    assert _sql("select count(*) from htr_readings where input_id=:i", i=photo["id"]) == 0


def test_a_photo_both_checks_find_too_dark_is_refused_and_the_customer_is_asked_for_another(client, cust, store, wcat, ai):
    ai["readers"] = [Reader({"issues": ["TOO_DARK"], "transcript": "Net Viet Nam"})]
    oid = client.post(f"{API}/orders", headers=cust, json={"order_type": "OT1_COPY_RESTORE"}).json()["id"]
    assert client.patch(f"{API}/orders/{oid}", headers=cust, json={
        "paper_type_id": wcat["paper"], "pen_type_id": wcat["gel"], "ink_color_id": wcat["gel_ink"]}).status_code == 200
    photo = _confirm(client, cust, oid, store, _dark_png())
    q = photo["quality_result"]
    assert "TOO_DARK" in q["issues"], q["issues"]                 # the system's own check found it too
    assert q["ai_blocking"] == ["TOO_DARK"] and "TOO_DARK" in q["blocking"] and photo["is_quality_warning"]
    r = client.post(f"{API}/orders/{oid}/submit", headers=cust, json={"terms_accepted": True})
    assert r.status_code == 422, r.text
    found = [p for p in r.json()["error"]["details"] if p.get("code") == "PHOTO_UNUSABLE"]
    assert found and found[0]["reasons"] == ["TOO_DARK"] and "chụp lại hoặc chọn ảnh khác" in found[0]["message"]
    # the Admin's OT-1 gate switch does not lift what both checks agreed on
    from app.services import photo_gate
    assert photo_gate.problems([(1, q)], gate_on=False)[0]["reasons"] == ["TOO_DARK"]
    # the AI alone finding it dark only warns
    ai["readers"] = [Reader({"issues": ["TOO_DARK"], "transcript": "x"})]
    oid2 = client.post(f"{API}/orders", headers=cust, json={"order_type": "OT1_COPY_RESTORE"}).json()["id"]
    q2 = _confirm(client, cust, oid2, store, _png())["quality_result"]
    assert q2["ai_blocking"] == [] and "TOO_DARK" not in q2["blocking"]


def test_the_ai_check_never_stops_an_upload(client, cust, store, wcat, ai):
    ai["readers"] = []
    _, photo = _ot2(client, cust, store, wcat)
    assert photo["quality_result"]["ai"]["status"] == "SKIPPED"
    ai["readers"] = [Reader("không phải JSON")]
    _, photo = _ot2(client, cust, store, wcat)
    assert photo["quality_result"]["ai"]["status"] == "UNREADABLE_ANSWER" and photo["quality_result"]["ai_blocking"] == []
    ai["settings"]["htr_daily_pages"] = 0
    _, photo = _ot2(client, cust, store, wcat)
    assert photo["quality_result"]["ai"]["status"] == "SKIPPED"
    ai["settings"]["photo_ai_check_enabled"] = False
    _, photo = _ot2(client, cust, store, wcat)
    assert "ai" not in photo["quality_result"]


# ---- the technician's photo of a written sheet ---------------------------------------------------------------------------
def test_the_technician_asks_the_ai_about_a_product_photo(client, cust, staff, mgr, wcat, robot, tech, store, ai):
    from tests.test_api_photos_acceptance import T, _add, _written
    oid, jid = _written(client, cust, staff, mgr, wcat, robot, tech)
    ph, _ = _add(client, tech, store, jid, "OVERALL")
    ai["readers"] = [Reader({"issues": [], "view": "CLOSE_UP", "transcript": "Kính gửi quí khách"})]
    st = client.get(f"{T}/ai-check/status", headers=tech[0]).json()
    assert st["enabled"] and st["available"] and st["providers"] == ["gemini"]
    r = client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=tech[0], json={})
    assert r.status_code == 201, r.text
    d = r.json()
    m = d["metrics"]
    assert d["method"] == photo_check.METHOD and d["verdict"] == "NEEDS_REVIEW" and m["finding"] == "LOOK_CLOSER" and "Chỉ để tham khảo" in d["advisory"]
    assert m["label"] == "OVERALL" and m["view"] == "CLOSE_UP" and m["label_matches"] is False
    assert m["expected_source"] == "SKETCH_WORDS" and m["expected_text"] == "Kính gửi quý khách"
    assert m["text"]["differences"] == [{"kind": "CHANGED", "at_word": 3, "expected": "quý", "read": "quí"}]
    assert ai["readers"][0].prompts == [photo_check.QC_PROMPT]
    # listed apart: Service G's list is unchanged for its clients
    assert [x["id"] for x in client.get(f"{T}/jobs/{jid}/ai-checks", headers=tech[0]).json()] == [d["id"]]
    assert client.get(f"{T}/jobs/{jid}/quality", headers=tech[0]).json() == []
    assert [x["id"] for x in client.get(f"{API}/manager/jobs/{jid}/ai-checks", headers=mgr[0] if isinstance(mgr, tuple) else mgr).json()] == [d["id"]]
    assert _sql("select qc_result::text from product_photos where id=:p", p=ph["id"]) == "PASS"      # the person's result stays
    assert _sql("select count(*) from audit_logs where action='QUALITY_AI_CHECK' and entity_id=:j", j=jid) == 1
    # a clean answer finds nothing; an unreadable one checks nothing
    ai["readers"] = [Reader({"issues": [], "view": "OVERALL", "transcript": "Kính gửi quý khách"})]
    assert client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=tech[0], json={}).json()["metrics"]["finding"] == "NOTHING_FOUND"
    ai["readers"] = [Reader("không phải JSON")]
    d = client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=tech[0], json={}).json()
    assert d["metrics"]["finding"] == "NOT_CHECKED" and d["verdict"] == "NEEDS_REVIEW"
    assert _sql("select count(*) from quality_evaluations where job_id=:j and verdict='FAIL'", j=jid) == 0
    # switch, page, someone else's job
    assert _err(client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=tech[0], json={"page": 3})) == "PAGE_OUT_OF_RANGE"
    ai["settings"]["qc_ai_enabled"] = False
    assert _err(client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=tech[0], json={})) == "AI_CHECK_DISABLED"
    from tests.test_quality_eval import _user_tech
    assert client.post(f"{T}/jobs/{jid}/photos/{ph['id']}/ai-check", headers=_user_tech(client)[0], json={}).status_code == 404
