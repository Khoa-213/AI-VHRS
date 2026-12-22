"""The AI assistant on a restoration order (OT-1), owner request 2026-11-29: the customer hands the photo to the assistant
and edits the restored strokes by talking to it. Without the assistant the upload flow is unchanged (test_u4_regions.py,
test_v2_htr_hints.py).

No real LLM: scripted providers, as in test_v2_order_assistant.py. The photo is a synthetic scan (test_u4_regions._scan),
the engine and the proposals are the real ones.
"""
from app.services.ai.llm import Reply
from tests.test_api_orders import API, _sql, _upload
from tests.test_api_workshop import _err, cust, store, wcat  # noqa: F401
from tests.test_u4_regions import _scan
from tests.test_u5_studio import Script, _call, providers  # noqa: F401
from tests.test_v2_order_assistant import _say, _tool_result

SK = "/sketch"
TEXT_TOOLS = {"list_templates", "update_text", "set_layout"}


def _draft(client, cust, wcat, store, photo: bytes | None = b"scan", mime="image/png"):
    """A restoration draft with its materials, and (by default) one photo. Never drawn."""
    oid = client.post(f"{API}/orders", headers=cust, json={"order_type": "OT1_COPY_RESTORE"}).json()["id"]
    assert client.patch(f"{API}/orders/{oid}", headers=cust, json={
        "paper_type_id": wcat["paper"], "pen_type_id": wcat["gel"], "ink_color_id": wcat["gel_ink"]}).status_code == 200
    if photo is not None:
        data = _scan() if photo == b"scan" else photo
        assert _upload(client, cust, oid, store, data, mime=mime)[0].status_code == 200
    return oid


def _tools_of(reply):
    return [(t["name"], t["ok"]) for t in reply["tool_calls"]]


def test_a_photo_handed_to_the_assistant_is_restored_in_the_same_turn(client, cust, wcat, store, providers):
    oid = _draft(client, cust, wcat, store)
    assert client.get(f"{API}/orders/{oid}{SK}", headers=cust).status_code == 404          # nothing drawn yet
    p = Script("anthropic", [_call("get_order"), Reply("Mình đã nhận ảnh của bạn.", [], 5, 5)])   # the model draws nothing
    providers["list"] = [p]
    r = _say(client, cust, oid, "Tôi vừa tải 1 ảnh lên. Hãy phục dựng nét chữ từ ảnh này.")
    assert r.status_code == 200, r.text
    body = r.json()

    seen = _tool_result(p, 0)["order"]                                    # what the model was told about the order
    assert seen["order_type"] == "OT1_COPY_RESTORE" and seen["sketch"] is None
    assert [(i["n"], i["is_pdf"]) for i in seen["images"]] == [(1, False)] and "quality" in seen["images"][0]
    assert not TEXT_TOOLS & set(p.seen[0]["tools"]) and {"generate_sketch", "edit_strokes", "set_options"} <= set(p.seen[0]["tools"])
    assert "OT1_COPY_RESTORE" in p.seen[0]["system"]                      # the prompt explains restoration orders

    # the turn restored the photo itself, so the proposal shows the strokes
    assert _tools_of(body["reply"])[-1] == ("generate_sketch", True)
    assert body["reply"]["content"].endswith("(Mình đã phục dựng nét chữ từ ảnh bạn tải lên và đính kèm trong đề xuất để bạn xem trước.)")
    prop = body["proposal"]
    assert [c["field"] for c in prop["changes"]] == ["sketch"] and prop["sketch_revision_id"]
    assert client.get(f"{API}/orders/{oid}{SK}", headers=cust).status_code == 404          # not on the order until applied
    assert client.post(f"{API}/orders/{oid}/assistant/proposals/{prop['id']}/apply", headers=cust).status_code == 200
    v = client.get(f"{API}/orders/{oid}{SK}", headers=cust).json()
    assert v["revision"]["id"] == prop["sketch_revision_id"] and not v["inputs_changed"]
    assert sum(len(pg["strokes"]) for pg in v["document"]["pages"]) > 0


def test_the_assistant_edits_the_restored_strokes_and_a_new_photo_is_restored_again(client, cust, wcat, store, providers):
    oid = _draft(client, cust, wcat, store)
    providers["list"] = [Script("anthropic", [_call("generate_sketch"), Reply("Đã phục dựng.", [], 5, 5)])]
    first = _say(client, cust, oid, "Phục dựng ảnh giúp tôi").json()
    assert _tools_of(first["reply"]) == [("generate_sketch", True)]       # drawn by the model: the turn does not draw twice
    assert client.post(f"{API}/orders/{oid}/assistant/proposals/{first['proposal']['id']}/apply", headers=cust).status_code == 200
    v = client.get(f"{API}/orders/{oid}{SK}", headers=cust).json()
    word = v["document"]["pages"][0]["words"][0]

    # the customer picks a word on the sketch and asks for it to be moved: only strokes are edited, by a named command
    move = Script("anthropic", [_call("edit_strokes", op="translate", word_ids=[word["id"]], params={"dx_mm": 1.0, "dy_mm": 0}),
                                Reply("Đã dời từ đó sang phải 1 mm.", [], 5, 5)])
    providers["list"] = [move]
    r = _say(client, cust, oid, "Dời từ này sang phải 1 mm", base_revision_id=v["revision"]["id"],
             selection={"word_ids": [word["id"]]})
    assert r.status_code == 200, r.text
    assert _tool_result(move, 0)["ok"] and _tools_of(r.json()["reply"]) == [("edit_strokes", True)]
    prop = r.json()["proposal"]
    assert [c["field"] for c in prop["changes"]] == ["sketch"]
    assert client.post(f"{API}/orders/{oid}/assistant/proposals/{prop['id']}/apply", headers=cust).status_code == 200
    moved = client.get(f"{API}/orders/{oid}{SK}", headers=cust).json()
    after = next(w for w in moved["document"]["pages"][0]["words"] if w["id"] == word["id"])
    assert abs((after["bbox"][0] - word["bbox"][0]) - 1.0) < 0.05 and moved["revision"]["author"] == "AI"

    # another photo arrives: the drawing is behind the photos, and the customer's edit is not thrown away without a yes
    assert _upload(client, cust, oid, store, _scan(faded_gray=120))[0].status_code == 200
    assert client.get(f"{API}/orders/{oid}{SK}", headers=cust).json()["inputs_changed"]
    providers["list"] = [Script("anthropic", [Reply("Mình thấy bạn vừa thêm ảnh.", [], 5, 5)])]
    again = _say(client, cust, oid, "Tôi vừa thêm 1 ảnh nữa").json()
    last = again["reply"]["tool_calls"][-1]
    assert (last["name"], last["ok"]) == ("generate_sketch", False)       # the edit made by the assistant stands in the way
    assert again["proposal"] is None                                      # nothing changed, so nothing to apply


def test_without_a_photo_or_with_a_pdf_nothing_is_drawn(client, cust, wcat, store, providers):
    empty = _draft(client, cust, wcat, store, photo=None)
    providers["list"] = [Script("anthropic", [Reply("Bạn hãy tải ảnh chữ viết tay lên nhé.", [], 5, 5)])]
    r = _say(client, cust, empty, "Tôi muốn phục dựng chữ viết tay của bà tôi")
    assert r.status_code == 200 and r.json()["reply"]["tool_calls"] == [] and r.json()["proposal"] is None

    pdf = _draft(client, cust, wcat, store, photo=b"%PDF-1.4\n%test\n", mime="application/pdf")
    p = Script("anthropic", [_call("get_order"), Reply("File PDF chưa xem trước được.", [], 5, 5)])
    providers["list"] = [p]
    r = _say(client, cust, pdf, "Tôi vừa tải 1 file lên")
    assert r.status_code == 200, r.text
    assert _tool_result(p, 0)["order"]["images"][0]["is_pdf"] is True
    assert _tools_of(r.json()["reply"]) == [("get_order", True)] and r.json()["proposal"] is None   # the engine is not asked
    assert _sql("select count(*) from sketch_revisions where order_id=:o", o=pdf) == 0
    assert _err(client.get(f"{API}/orders/{pdf}{SK}", headers=cust)) is not None


def test_a_restoration_only_proposed_does_not_change_the_price_until_it_is_applied(client, cust, wcat, store, providers):
    """2026-12-22: the restoration counts the letters again; that count belongs to the proposal like the price it gives."""
    from app.services import char_estimate
    from app.services.stroke_ai import recovery_v2
    recovery_v2._ONE_AT_A_TIME.acquire()                    # uploaded while another restoration runs: the rough count
    try:
        oid = _draft(client, cust, wcat, store)
    finally:
        recovery_v2._ONE_AT_A_TIME.release()

    def price():
        o = client.get(f"{API}/orders/{oid}", headers=cust).json()
        est = client.post(f"{API}/pricing/estimate", headers=cust, json={
            "order_type": "OT1_COPY_RESTORE", "order_id": oid, "paper_type_id": wcat["paper"], "pen_type_id": wcat["gel"],
            "ink_color_id": wcat["gel_ink"]}).json()
        q = next(i for i in o["inputs"] if i["kind"] == "ORIGINAL_IMAGE")["quality_result"]
        return q, o["char_count"], (est["chars_min"], est["chars_max"], est["price_min"], est["price_max"])

    before = price()
    assert before[0]["method"] == "opencv-heuristic-v1"
    turn = lambda: _say(client, cust, oid, "Phục dựng ảnh này").json()["proposal"]["id"]   # noqa: E731
    providers["list"] = [Script("anthropic", [_call("generate_sketch"), Reply("Xong.", [], 5, 5)])]
    pid = turn()
    assert price() == before                                # pending
    assert client.post(f"{API}/orders/{oid}/assistant/proposals/{pid}/reject", headers=cust).status_code == 200
    assert client.patch(f"{API}/orders/{oid}", headers=cust, json={"customer_note": "x"}).status_code == 200
    assert price() == before                                # refused, then priced again by an ordinary change
    providers["list"] = [Script("anthropic", [_call("generate_sketch"), Reply("Xong.", [], 5, 5)])]
    pid = turn()
    assert client.post(f"{API}/orders/{oid}/assistant/proposals/{pid}/apply", headers=cust).status_code == 200
    q, count, est = price()
    assert q["method"] == char_estimate.METHOD_RESTORED and count != before[1] and est[:2] == (q["chars_min"], q["chars_max"])
