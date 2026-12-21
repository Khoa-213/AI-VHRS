"""Photos of real orders on the home page with the customer's consent (migration 0044, owner request 2026-12-07), on the
real database.

The order goes through the real flow (production, QC-passed photos, acceptance) with the helpers of the photo tests. The
public list also holds real posts, so the tests look for their own rows by id.
"""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from tests.test_api_orders import API, _sql
from tests.test_api_photos_acceptance import _add, _written
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_technician import _post
from tests.test_api_workshop import _err, _user, cust, manager, policy, staff, store, wcat  # noqa: F401

O = f"{API}/orders"
S = f"{API}/workshop/showcase"


def _public(client) -> dict[int, dict]:
    r = client.get(f"{API}/catalog/showcase", params={"limit": 50})
    assert r.status_code == 200, r.text
    return {p["id"]: p for p in r.json()}


def _candidates(client, h, oid) -> list[dict]:
    r = client.get(f"{S}/candidates", headers=h, params={"limit": 50})
    assert r.status_code == 200, r.text
    return [c for c in r.json()["items"] if c["order_id"] == oid]


def _consent(client, cust, oid, allow, expect=200):
    r = client.put(f"{O}/{oid}/showcase-consent", headers=cust, json={"allow": allow})
    assert r.status_code == expect, r.text
    return r


def _photo_order(client, cust, staff, mgr, wcat, robot, tech, store):
    """Written, two QC-passed photos submitted (AWAITING_ACCEPTANCE). Returns (order id, [photo ids], [storage paths])."""
    oid, jid = _written(client, cust, staff, mgr, wcat, robot, tech)
    r = _consent(client, cust, oid, True, expect=409)                       # no photo yet: nothing to agree to
    assert _err(r) == "SHOWCASE_CONSENT_NOT_AVAILABLE"
    a, pa = _add(client, tech, store, jid, "OVERALL", seed=1)
    b, pb = _add(client, tech, store, jid, "CLOSE_UP", seed=2)
    _post(client, tech, jid, "photos/submit", status=200)
    return oid, [a["id"], b["id"]], [pa, pb]


def test_a_consented_order_photo_goes_on_the_home_page_and_leaves_when_the_customer_says_no(
        client, cust, staff, mgr, wcat, robot, tech, store):
    oid, photos, paths = _photo_order(client, cust, staff, mgr, wcat, robot, tech, store)
    sh = staff[0]
    view = client.get(f"{O}/{oid}/product-photos", headers=cust).json()
    assert view["showcase_consent"] is None and view["showcase_consent_at"] is None          # not asked yet

    # who may answer
    other, _ = _user(client, "CUSTOMER")
    assert _consent(client, other, oid, True, expect=404)
    assert client.put(f"{O}/{oid}/showcase-consent", headers=sh, json={"allow": True}).status_code == 403
    assert client.put(f"{O}/{oid}/showcase-consent", headers=cust, json={}).status_code == 422

    body = _consent(client, cust, oid, True).json()
    assert body["showcase_consent"] is True and body["showcase_consent_at"] and body["hidden_post_ids"] == []
    assert client.get(f"{O}/{oid}/product-photos", headers=cust).json()["showcase_consent"] is True
    _consent(client, cust, oid, True)                                                         # same answer: no new audit row
    assert _sql("select count(*) from audit_logs where action='ORDER_SHOWCASE_CONSENT' and entity_id=:o", o=oid) == 1

    # not accepted yet: not a candidate, cannot be posted
    assert _candidates(client, sh, oid) == []
    r = client.post(f"{S}/from-photo", headers=sh, json={"photo_id": photos[0], "title": "Thư tay"})
    assert r.status_code == 409 and _err(r) == "PHOTO_NOT_SHOWABLE"
    assert client.post(f"{O}/{oid}/accept", headers=cust).status_code == 200

    cands = _candidates(client, sh, oid)
    assert sorted(c["photo_id"] for c in cands) == sorted(photos)
    assert all(c["post_ids"] == [] and c["url"] and c["order_code"] and c["consent_at"] for c in cands)
    assert client.get(f"{S}/candidates", headers=cust).status_code == 403
    assert client.post(f"{S}/from-photo", headers=cust, json={"photo_id": photos[0], "title": "x"}).status_code == 403
    r = client.post(f"{S}/from-photo", headers=sh, json={"photo_id": 999999999, "title": "x"})
    assert r.status_code == 404 and _err(r) == "PHOTO_NOT_FOUND"
    r = client.post(f"{S}/from-photo", headers=sh, json={"photo_id": photos[0], "title": "   "})
    assert r.status_code == 422

    # the Staff posts one: the post has its own copy, re-encoded (no EXIF), under showcase/order-<id>/
    r = client.post(f"{S}/from-photo", headers=sh, json={"photo_id": photos[0], "title": "Thư tay viết bằng robot",
                                                         "sort_order": 3})
    assert r.status_code == 201, r.text
    post = r.json()
    order_type = _sql("select order_type::text from orders where id=:o", o=oid)
    assert post["order_id"] == oid and post["source_photo_id"] == photos[0] and post["order_type"] == order_type
    assert post["image_path"].startswith(f"showcase/order-{oid}/") and post["image_path"].endswith(".webp")
    copy = store.read(post["image_path"])
    assert copy[:4] == b"RIFF" and copy[8:12] == b"WEBP" and post["image_path"] != paths[0]
    shown = _public(client)[post["id"]]
    assert shown["title"] == "Thư tay viết bằng robot" and "order_id" not in shown and "source_photo_id" not in shown
    # the order of this flow was sent without a sketch of its own: the wall hangs its words in the template on the order's
    # paper, pen and ink (what the customer sees under "what you sent"), as a JPEG beside the post's photo
    sketch_path = post["image_path"][:-len(".webp")] + ".sketch.jpg"
    assert _sql("select current_sketch_revision_id from orders where id=:o", o=oid) is None
    assert _sql("select count(*) from order_inputs where order_id=:o and kind='TEXT_CONTENT' and template_id is not null", o=oid) == 1
    assert shown["sketch_url"] and shown["sketch_url"] != shown["image_url"]
    assert store.read(sketch_path)[:3] == b"\xff\xd8\xff"
    assert next(c for c in _candidates(client, sh, oid) if c["photo_id"] == photos[0])["post_ids"] == [post["id"]]
    assert _sql("select (new_value->>'order_id')::bigint from audit_logs where action='SHOWCASE_CREATE' and entity_id=:p",
                p=post["id"]) == oid

    # the customer photos are purged later (BR-23): the post keeps its picture
    store.delete(paths[0])
    assert post["id"] in _public(client)
    r = client.post(f"{S}/from-photo", headers=sh, json={"photo_id": photos[0], "title": "Lần hai"})
    assert r.status_code == 409 and _err(r) == "PHOTO_FILE_GONE"

    # the customer takes it back: hidden at once, cannot come back, no new post, not a candidate
    body = _consent(client, cust, oid, False).json()
    assert body["showcase_consent"] is False and body["hidden_post_ids"] == [post["id"]]
    assert post["id"] not in _public(client) and _candidates(client, sh, oid) == []
    r = client.post(f"{S}/from-photo", headers=sh, json={"photo_id": photos[1], "title": "x"})
    assert r.status_code == 409 and _err(r) == "SHOWCASE_CONSENT_REQUIRED"
    r = client.patch(f"{S}/{post['id']}", headers=sh, json={"is_visible": True})
    assert r.status_code == 409 and _err(r) == "SHOWCASE_CONSENT_REQUIRED"
    assert client.patch(f"{S}/{post['id']}", headers=sh, json={"title": "Đổi tên"}).status_code == 200   # other edits still ok
    _sql("update showcase_posts set is_visible = true where id=:p returning 1", p=post["id"])  # a flag left on by mistake
    assert post["id"] not in _public(client)                                                 # still never public
    _sql("update showcase_posts set is_visible = false where id=:p returning 1", p=post["id"])

    # yes again: the Staff may show it again
    _consent(client, cust, oid, True)
    r = client.patch(f"{S}/{post['id']}", headers=sh, json={"is_visible": True})
    assert r.status_code == 200 and post["id"] in _public(client)
    assert any(p["id"] == post["id"] and p["order_id"] == oid for p in client.get(S, headers=sh).json())

    assert client.delete(f"{S}/{post['id']}", headers=sh).status_code == 204
    assert store.read(post["image_path"]) is None and store.read(sketch_path) is None
    assert _sql("select count(*) from audit_logs where action='ORDER_SHOWCASE_CONSENT' and entity_id=:o", o=oid) == 3


def test_a_no_at_the_same_time_as_a_new_post_never_leaves_a_shown_post(client, cust, staff, mgr, wcat, robot, tech, store):
    oid, photos, _ = _photo_order(client, cust, staff, mgr, wcat, robot, tech, store)
    _consent(client, cust, oid, True)
    assert client.post(f"{O}/{oid}/accept", headers=cust).status_code == 200

    def act(which):
        with TestClient(app) as c:
            if which == "no":
                return c.put(f"{O}/{oid}/showcase-consent", headers=cust, json={"allow": False}).status_code
            return c.post(f"{S}/from-photo", headers=staff[0], json={"photo_id": photos[1], "title": "Cùng lúc"}).status_code

    with ThreadPoolExecutor(2) as ex:
        no_code, post_code = list(ex.map(act, ["no", "post"]))
    assert no_code == 200 and post_code in (201, 409)
    assert _sql("select showcase_consent from orders where id=:o", o=oid) is False
    assert _sql("select count(*) from showcase_posts where order_id=:o and is_visible", o=oid) == 0
    assert all(p.get("id") not in _public(client) for p in client.get(S, headers=staff[0]).json() if p["order_id"] == oid)


def test_a_customer_can_always_say_no_even_when_the_photos_are_gone_for_a_rewrite(
        client, cust, staff, mgr, wcat, robot, tech, store):
    oid, _, _ = _photo_order(client, cust, staff, mgr, wcat, robot, tech, store)
    _consent(client, cust, oid, True)
    r = client.post(f"{O}/{oid}/rewrite", headers=cust, json={"reason_code": "WORKSHOP_ERROR", "note": "chữ bị lem mực"})
    assert r.status_code == 200 and r.json()["order_status"] == "CONFIRMED"                 # back in production, no photo now
    assert _err(_consent(client, cust, oid, True, expect=409)) == "SHOWCASE_CONSENT_NOT_AVAILABLE"
    assert _consent(client, cust, oid, False).json()["showcase_consent"] is False            # a "no" is always heard
    assert _err(_consent(client, cust, oid, False, expect=409)) == "SHOWCASE_CONSENT_NOT_AVAILABLE"   # nothing left to take back


def test_the_home_page_hangs_what_the_customer_sent_and_the_qc_photo_is_the_close_up(
        client, cust, staff, mgr, wcat, robot, tech, store, monkeypatch):
    """Owner 2026-12-08: the picture on the wall is the customer's sketch drawn in the order's paper, pen and ink (the
    "what the customer sent" picture, without the order code); the QC photo stays the close-up."""
    from app.services import sketch_work
    drawn: list[tuple[int, bool]] = []                              # (order, with the order code); other posts too

    def sent(self, order):                                          # as if the order was sent with a sketch
        return (None, {"pages": []})

    def render(self, order, doc, page, materials=None, *, mark_code=True):
        drawn.append((order.id, mark_code))
        return b"\xff\xd8\xff\xe0 sketch of " + str(order.id).encode()

    oid, photos, _ = _photo_order(client, cust, staff, mgr, wcat, robot, tech, store)
    _consent(client, cust, oid, True)
    assert client.post(f"{O}/{oid}/accept", headers=cust).status_code == 200
    monkeypatch.setattr(sketch_work.SketchWorkService, "sent_sketch", sent)
    monkeypatch.setattr(sketch_work.SketchWorkService, "render", render)
    sh = staff[0]
    post = client.post(f"{S}/from-photo", headers=sh, json={"photo_id": photos[1], "title": "Nét khách gửi"}).json()
    path = post["image_path"][:-len(".webp")] + ".sketch.jpg"
    assert store.read(path).startswith(b"\xff\xd8\xff") and drawn == [(oid, False)]     # never the order code
    shown = _public(client)[post["id"]]
    assert shown["sketch_url"] and shown["sketch_url"] != shown["image_url"]

    store.delete(path)                                              # lost, or a post from before: drawn again by the list
    assert _public(client)[post["id"]]["sketch_url"] is None
    assert next(p for p in client.get(S, headers=sh).json() if p["id"] == post["id"])["sketch_url"]
    assert _public(client)[post["id"]]["sketch_url"] and drawn.count((oid, False)) == 2
    client.get(S, headers=sh)
    assert drawn.count((oid, False)) == 2 and all(not code for _, code in drawn)   # kept: not drawn on every list

    assert client.delete(f"{S}/{post['id']}", headers=sh).status_code == 204
    assert store.read(path) is None
