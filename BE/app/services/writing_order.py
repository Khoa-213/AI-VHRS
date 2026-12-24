"""The order a person writes the strokes in: the queue for the GPU machine and the check of what it answers.

The sketch comes first, always: a job is made after an official version is saved, and the answer only says in which order the
strokes of a word are written, which of them run the other way, and where they are cut and joined into one line of the pen. The model never runs in this process (512 MB on Render);
`stroke_worker/` on another machine asks for a job over HTTPS, holds it by a lease and sends the answer back.

What the machine sends is untrusted. `apply_result` builds the new document from the strokes WE have (the answer holds ids, no
coordinates) and `check_same_strokes` compares the two documents on its own, without looking at the answer: same pages, same
strokes point by point (forward or reversed), nothing in another word, everything that may not move still in its place. It is
run when the answer arrives and again right before a version is saved from it. Words that are cut and joined are built and
compared in `pen_lines.py`: the same ink, not the same strokes. `geometry_hash` cannot do this: it depends on
the order.

Nothing here may break the saving of a sketch: a job that cannot be made is logged and the sketch keeps its order.
"""
from __future__ import annotations

import copy
import logging
import math
import secrets
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.integrations.storage import ObjectStorage
from app.models.order import Order, OrderStatus, OrderType
from app.models.sketch import Sketch
from app.models.writing_order import StrokeWorker, WritingOrder, WritingOrderStatus as St
from app.repositories.catalog import CatalogRepository
from app.services import pen_lines, sketch_geometry as geo

log = logging.getLogger(__name__)

# The model every answer must come from; the same two values are pinned in stroke_worker/vhrs_strokes/weights.py.
MODEL_NAME = "Derendering/InkSight-Small-p"
MODEL_REVISION = "8514f237f318b83fe3d27c49989daaa4de9dabb9"
# /1 measured by the length of a line, so on a long line it took any letters for these ones (2026-12-23): not accepted any more,
# a machine with that code gets its answer refused and the sketch keeps its order.
# /3 = /2 plus `lines`: the strokes of a word cut and joined (2026-12-24). /2 is still taken: a machine that is not updated yet, and
# answers stored before, give the order only.
RESULT_FORMAT = "vhrs-stroke-order/3"
FORMATS = ("vhrs-stroke-order/2", RESULT_FORMAT)
MOVABLE = ("base", "mark")               # canvas, manual and watermark strokes never move

SETTINGS_DEFAULTS: dict[str, Any] = {    # admin_system.SPECS uses these
    "stroke_order_engine": "inksight",
    "stroke_order_types": ["OT1_COPY_RESTORE"],
    "stroke_order_wait_seconds": 60,
}
OFF, SHADOW, INKSIGHT = "off", "shadow", "inksight"

LEASE = timedelta(minutes=3)             # the worker beats every 10 s; a machine that is switched off frees its job after this
MAX_RUN = timedelta(minutes=60)          # a model that hangs while the heartbeat thread goes on does not keep the job for ever
MAX_ATTEMPTS = 3                         # a sketch that takes the machine down is not handed out for ever
ALIVE = timedelta(seconds=45)            # not heard from for longer than this = switched off
TOUCH_EVERY = timedelta(seconds=5)       # the worker asks every 3 s: last_seen_at is not written every time
WAITING = (St.PENDING.value, St.RUNNING.value)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------------------------------------- settings
def configured() -> bool:
    return bool((get_settings().stroke_worker_key or "").strip())


def wants_ink(order: Order) -> bool:
    """Level 2 (services/ink_version.py) is for restorations where the customer allowed help, never for a faithful one."""
    return order.order_type == OrderType.OT1_COPY_RESTORE and order.restoration_mode == "ASSISTED"


def _setting(session: Session, key: str) -> Any:
    return CatalogRepository(session).setting(key, SETTINGS_DEFAULTS[key])


def engine_mode(session: Session) -> str:
    return _setting(session, "stroke_order_engine")


def enabled_for(session: Session, order: Order) -> bool:
    """InkSight (or shadow) is on, a worker key exists and this order type is on the list."""
    return (configured() and engine_mode(session) != OFF
            and order.order_type.value in _setting(session, "stroke_order_types"))


# ---------------------------------------------------------------------------------------------------------- the check
class Rejected(ValueError):
    """The answer (or the document made from it) breaks a rule; `code` is what is recorded."""

    def __init__(self, code: str, where: str = ""):
        super().__init__(f"{code}: {where}" if where else code)
        self.code = code


def apply_result(document: dict[str, Any], result: dict[str, Any],
                 lines_kept: dict[tuple[int, str], str | None] | None = None) -> dict[str, Any]:
    """A copy of `document` in the order `result` gives, already checked. Raises Rejected; then nothing of it is used.
    A word whose `lines` do not pass is written in the plain order; `lines_kept` is told why (None = they are used)."""
    if result.get("format") not in FORMATS:
        raise Rejected("FORMAT_UNKNOWN")
    new = copy.deepcopy(document)
    pages = {p["no"]: p for p in new["pages"]}
    done: set[tuple[int, str]] = set()
    for answer in result.get("words") or []:
        where = f"page {answer.get('page')} word {answer.get('word')}"
        page = pages.get(answer.get("page"))
        word = next((w for w in page.get("words") or [] if w["id"] == answer.get("word")), None) if page else None
        if word is None:
            raise Rejected("WORD_UNKNOWN", where)
        if (page["no"], word["id"]) in done:
            raise Rejected("WORD_TWICE", where)
        done.add((page["no"], word["id"]))
        if answer.get("status") != "APPLIED":
            continue
        strokes = page["strokes"]
        slots = [i for i, s in enumerate(strokes) if s.get("word") == word["id"] and s["kind"] in MOVABLE]
        by_id = {strokes[i]["id"]: strokes[i] for i in slots}
        order, turned = answer.get("order") or [], answer.get("reversed") or []
        if len(order) != len(slots) or set(order) != set(by_id):
            raise Rejected("NOT_A_PERMUTATION", where)
        if len(set(turned)) != len(turned) or not set(turned) <= set(by_id):
            raise Rejected("REVERSED_UNKNOWN", where)
        for slot, stroke_id in zip(slots, order):
            strokes[slot] = by_id[stroke_id]
        for stroke_id in turned:
            by_id[stroke_id]["points"].reverse()
        place = {s["id"]: i for i, s in enumerate(strokes)}
        word["stroke_ids"] = sorted(word["stroke_ids"], key=lambda i: place.get(i, -1))
    check_same_strokes(document, new)
    asked = {(w["page"], w["word"]): w["lines"] for w in result.get("words") or [] if w.get("status") == "APPLIED" and w.get("lines")}
    if asked and result["format"] == RESULT_FORMAT:
        verdict = pen_lines.join(document, new, asked, MOVABLE)
        if lines_kept is not None:
            lines_kept.update(verdict)
        wrong = pen_lines.differences(document, new, MOVABLE)
        if wrong:
            raise Rejected(*wrong)
    return new


def check_same_strokes(before: dict[str, Any], after: dict[str, Any]) -> None:
    """The two documents draw the same strokes; only the order and direction inside words may differ (Rejected if not)."""
    if len(before["pages"]) != len(after["pages"]):
        raise Rejected("PAGES_DIFFER")
    for a, b in zip(before["pages"], after["pages"]):
        where = f"page {a.get('no')}"
        if any(a.get(k) != b.get(k) for k in ("no", "paper_size", "width_mm", "height_mm")):
            raise Rejected("PAPER_DIFFERS", where)
        old, new = {s["id"]: s for s in a["strokes"]}, {s["id"]: s for s in b["strokes"]}
        if len(old) != len(a["strokes"]) or len(new) != len(b["strokes"]):
            raise Rejected("STROKE_TWICE", where)
        if old.keys() != new.keys():
            raise Rejected("STROKES_DIFFER", where)
        for sid, s in old.items():
            t = new[sid]
            if {k: v for k, v in s.items() if k != "points"} != {k: v for k, v in t.items() if k != "points"}:
                raise Rejected("STROKE_CHANGED", f"{where} stroke {sid}")          # kind, word, provenance, edits
            if t["points"] != s["points"] and t["points"] != s["points"][::-1]:
                raise Rejected("POINTS_CHANGED", f"{where} stroke {sid}")
        for s, t in zip(a["strokes"], b["strokes"]):                                # place by place
            if s.get("word") != t.get("word"):
                raise Rejected("WORD_ORDER_CHANGED", where)
            if (s["kind"] not in MOVABLE or not s.get("word") or t["kind"] not in MOVABLE) and s != t:
                raise Rejected("FIXED_STROKE_MOVED", f"{where} stroke {s['id']}")
        _check_words(a, b, where)


def _check_words(a: dict[str, Any], b: dict[str, Any], where: str) -> None:
    def rest(page: dict[str, Any], *without: str) -> list[dict[str, Any]]:
        return [{k: v for k, v in w.items() if k not in without} for w in page.get("words") or []]

    if rest(a, "stroke_ids") != rest(b, "stroke_ids") or any(a.get(k) != b.get(k) for k in ("lines", "paragraphs")):
        raise Rejected("WORDS_CHANGED", where)
    owner = {s["id"]: s.get("word") for s in b["strokes"]}
    place = {s["id"]: i for i, s in enumerate(b["strokes"])}
    for v, w in zip(a.get("words") or [], b.get("words") or []):
        ids = w["stroke_ids"]
        if sorted(v["stroke_ids"]) != sorted(ids) or any(owner.get(i) != w["id"] for i in ids):
            raise Rejected("STROKE_IN_ANOTHER_WORD", f"{where} word {w['id']}")
        if ids != sorted(ids, key=place.get):
            raise Rejected("WORDS_CHANGED", f"{where} word {w['id']}")


def _kept(document: dict[str, Any], result: dict[str, Any], ms: int, new: dict[str, Any],
          lines_kept: dict[tuple[int, str], str | None]) -> tuple[dict[str, Any], dict[str, Any]]:
    """What is stored of an answer that passed: known fields only, and the counts made here, not the ones sent. `new` = the
    document made from it; lines that were not used are not stored."""
    fields = ("page", "word", "status", "reason", "distance", "covered", "unclear", "unmatched")
    words = []
    for w in result["words"]:
        out = {k: w.get(k) for k in fields}
        if w["status"] == "APPLIED":
            out.update(order=w["order"], reversed=w["reversed"])
            if lines_kept.get((w["page"], w["word"]), "") is None:
                out["lines"] = w["lines"]
        words.append(out)
    was, now = ({(p["no"], w["id"]): [(s["id"], s["points"]) for s in p["strokes"] if s.get("word") == w["id"] and s["kind"] in MOVABLE]
                 for p in d["pages"] for w in p.get("words") or []} for d in (document, new))
    applied = [w for w in words if w["status"] == "APPLIED"]
    stats = {"words": len(was), "applied": len(applied), "kept": len(was) - len(applied),
             "changed": sum(1 for w in applied if now[w["page"], w["word"]] != was[w["page"], w["word"]]),
             "strokes_before": sum(map(len, was.values())), "strokes_after": sum(map(len, now.values())),
             "lines_refused": dict(Counter(why for why in lines_kept.values() if why)),
             "kept_reasons": dict(Counter(w["reason"] or "UNKNOWN" for w in words if w["status"] != "APPLIED")), "ms": ms}
    return {"format": result["format"], "words": words}, stats


def for_worker(document: dict[str, Any]) -> dict[str, Any]:
    """The strokes, words and ids; not the text, the labels, the engine record, the order or anything about the customer."""
    return {"format": document.get("format"), "pages": [{
        "no": p["no"],
        "strokes": [{"id": s["id"], "kind": s["kind"], "points": s["points"], "word": s.get("word")} for s in p["strokes"]],
        "words": [{"id": w["id"], "stroke_ids": w["stroke_ids"]} for w in p.get("words") or []],
    } for p in document["pages"]]}


# ---------------------------------------------------------------------------------------------------------- the queue
def queue_after_save(session: Session, order: Order, sketch: Sketch) -> None:
    """Called by SketchService._persist for every official version not made by this step. Never raises: the savepoint keeps
    an error here away from the sketch that was just saved."""
    try:
        with session.begin_nested():
            cancel_older(session, order.id, sketch.id)
            if enabled_for(session, order):
                queue(session, sketch)
    except Exception:                                            # noqa: BLE001  the sketch matters more than its job
        log.exception("stroke order: no job for sketch %s", sketch.id)


def cancel_older(session: Session, order_id: int, newest_sketch_id: int) -> None:
    others = select(Sketch.id).where(Sketch.order_id == order_id, Sketch.id != newest_sketch_id)
    session.execute(update(WritingOrder).where(WritingOrder.sketch_id.in_(others), WritingOrder.status.in_(WAITING))
                    .values(status=St.CANCELLED.value, error="NEWER_VERSION", lease_token=None, lease_until=None, finished_at=_now())
                    .execution_options(synchronize_session="fetch"))


def job_of(session: Session, sketch: Sketch, *, lock: bool = False) -> WritingOrder | None:
    stmt = select(WritingOrder).where(WritingOrder.sketch_id == sketch.id, WritingOrder.source_sha256 == sketch.content_hash,
                                      WritingOrder.model_revision == MODEL_REVISION)
    return session.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)


def queue(session: Session, sketch: Sketch) -> WritingOrder:
    """The job of this version: made now, or put back in the queue when it failed or was cancelled."""
    job = job_of(session, sketch, lock=True)
    if job is None:
        job = WritingOrder(sketch_id=sketch.id, source_sha256=sketch.content_hash, model_name=MODEL_NAME,
                           model_revision=MODEL_REVISION, status=St.PENDING.value, attempts=0, queued_at=_now())
        session.add(job)
    elif job.status in (St.FAILED.value, St.CANCELLED.value):
        job.status, job.attempts, job.queued_at = St.PENDING.value, 0, _now()
        job.error = job.result = job.stats = job.ink_uri = job.lease_token = job.lease_until = None
        job.worker_name = job.started_at = job.finished_at = None
    session.flush()
    return job


# ---------------------------------------------------------------------------------------------------------- finalize
def made_by_this_step(session: Session, sketch: Sketch) -> bool:
    """The version came out of an answer already. Read from the queue, not from `engine.name`: a region edit copies the
    engine record of the version it starts from."""
    return session.scalar(select(func.count()).select_from(WritingOrder).where(
        or_(WritingOrder.applied_sketch_id == sketch.id, WritingOrder.adopted_sketch_id == sketch.id))) > 0


def seconds_left(session: Session, job: WritingOrder) -> int:
    """How much longer finalizing may be held up by this job, counted from when it was queued."""
    until = job.queued_at + timedelta(seconds=_setting(session, "stroke_order_wait_seconds"))
    return max(0, math.ceil((until - _now()).total_seconds()))


def reason_of(job: WritingOrder) -> str | None:
    """The code at the start of `error` ("REJECTED POINTS_CHANGED: ..." -> "REJECTED"); the rest is for the record only."""
    return job.error.split()[0].rstrip(":") if job.error else None


@dataclass(frozen=True)
class Choice:
    """What finalize does: apply `job` (or use the version already made from it), or go on with the order it has."""
    job: WritingOrder | None
    reason: str | None                   # why the order stays; None with a job, and when the step is off for this order


def choose(session: Session, order: Order, sketch: Sketch, *, skip: bool = False) -> Choice:
    """Raises 409 STROKE_ORDER_PENDING only while a live machine still has time to answer. The caller holds the order's lock
    and has changed nothing yet: a job queued here is committed before that error, or it would be rolled back with it and
    every new try would wait for a job that does not exist."""
    if not enabled_for(session, order):
        return Choice(None, None)
    if made_by_this_step(session, sketch):
        return Choice(None, "ALREADY_ORDERED")
    if engine_mode(session) == SHADOW:
        return Choice(None, "SHADOW")
    job = job_of(session, sketch, lock=True)
    if skip:
        return _go_on(session, job, "SKIPPED")
    if job is not None and job.status == St.READY.value:
        return Choice(job, None) if (job.stats or {}).get("changed") else Choice(None, "NOTHING_TO_CHANGE")
    if job is not None and job.status == St.FAILED.value:
        return Choice(None, reason_of(job) or "FAILED")
    if not worker_alive(session):
        return _go_on(session, job, "NO_WORKER")
    if job is None or job.status == St.CANCELLED.value:
        job = queue(session, sketch)
    left = seconds_left(session, job)
    if left <= 0:
        return _go_on(session, job, "WAIT_EXCEEDED")
    session.commit()
    raise AppError(409, "STROKE_ORDER_PENDING",
                   "Máy đang xếp thứ tự nét cho giống người viết. Vui lòng bấm chốt lại sau ít giây.",
                   {"retry_after_seconds": min(5, left), "seconds_left": left})


def _go_on(session: Session, job: WritingOrder | None, reason: str) -> Choice:
    if job is not None and job.status in WAITING:                # nobody will use the answer any more
        job.status, job.error, job.finished_at = St.CANCELLED.value, reason, _now()
        job.lease_token = job.lease_until = None
        session.flush()
    return Choice(None, reason)


def refuse(job: WritingOrder, exc: Rejected) -> None:
    job.status, job.error, job.finished_at, job.result = St.FAILED.value, f"REJECTED {exc}"[:500], _now(), None


def check_regions(before: dict[str, Any], after: dict[str, Any], regions: list[Any]) -> list[tuple[int, int]]:
    """For every region row (a range of strokes on its page) the range that holds the same writing now."""
    out = []
    for r in regions:
        place = pen_lines.moved_range(before["pages"][r.page_no - 1], after["pages"][r.page_no - 1], r.stroke_start, r.stroke_end, MOVABLE)
        if place is None:
            raise Rejected("REGION_CHANGED", f"page {r.page_no} region {r.region_no}")
        out.append(place)
    return out


# ---------------------------------------------------------------------------------------------------------- for the Staff
def status(session: Session, order: Order, sketch: Sketch) -> dict[str, Any]:
    out: dict[str, Any] = {"state": "NOT_APPLICABLE", "mode": engine_mode(session) if configured() else OFF, "reason": None,
                           "worker_alive": worker_alive(session), "seconds_left": None, "words": None, "words_applied": None,
                           "words_changed": None, "words_kept": None, "kept_reasons": {}, "applied_version": None,
                           "ink": {"allowed": wants_ink(order), "available": False, "words": None, "words_used": None, "kept_reasons": {},
                                   "previews": [], "adopted_version": None}}
    if out["mode"] == OFF:
        return {**out, "state": "OFF"}
    if order.order_type.value not in _setting(session, "stroke_order_types"):
        return {**out, "reason": "ORDER_TYPE"}
    if made_by_this_step(session, sketch):
        return {**out, "reason": "ALREADY_ORDERED"}
    job = job_of(session, sketch)
    if job is None or job.status == St.CANCELLED.value:
        return {**out, "reason": (reason_of(job) if job else None) or "NO_JOB"}
    out.update(state=job.status, reason=reason_of(job))
    if job.status in WAITING:
        out["seconds_left"] = seconds_left(session, job)
    if job.stats:
        out.update(words=job.stats["words"], words_applied=job.stats["applied"], words_changed=job.stats["changed"],
                   words_kept=job.stats["kept"], kept_reasons=job.stats["kept_reasons"])
    if job.applied_sketch_id:
        out["applied_version"] = session.get(Sketch, job.applied_sketch_id).version
    ink = (job.stats or {}).get("ink")
    if ink and wants_ink(order):
        out["ink"].update(available=job.ink_uri is not None and out["mode"] == INKSIGHT, words=ink["words"], words_used=ink["used"],
                          kept_reasons=ink["kept_reasons"], previews=ink.get("previews") or [])
        if job.adopted_sketch_id:
            out["ink"]["adopted_version"] = session.get(Sketch, job.adopted_sketch_id).version
    return out


def retry(session: Session, order: Order, sketch: Sketch) -> None:
    """The Staff ask again before finalizing: a new job, and the wait counted from now. An answer that is there is kept."""
    if sketch.is_final:
        raise AppError(409, "SKETCH_ALREADY_FINAL", "Phác thảo này đã chốt nên không xếp lại thứ tự nét nữa.")
    if not enabled_for(session, order) or made_by_this_step(session, sketch):
        raise AppError(409, "STROKE_ORDER_NOT_APPLICABLE", "Phác thảo này không dùng bước xếp thứ tự nét.")
    job = queue(session, sketch)
    if job.status == St.PENDING.value:
        job.queued_at = _now()
        session.flush()


def worker_alive(session: Session) -> bool:
    return session.scalar(select(func.count()).select_from(StrokeWorker).where(
        StrokeWorker.model_revision == MODEL_REVISION, StrokeWorker.last_seen_at > _now() - ALIVE)) > 0


@dataclass(frozen=True)
class Worker:
    name: str
    model: str
    model_revision: str
    device: str | None = None


class WritingOrderQueue:
    """The four calls of the GPU machine. The key was checked by the route."""

    def __init__(self, session: Session, storage: ObjectStorage | None):
        self.session, self.storage = session, storage

    def _seen(self, who: Worker) -> None:
        if who.model != MODEL_NAME or who.model_revision != MODEL_REVISION:
            raise AppError(409, "MODEL_REVISION_MISMATCH",
                           "Máy GPU đang dùng bản mô hình khác với bản máy chủ chấp nhận; hãy cập nhật stroke_worker.",
                           {"expected": MODEL_REVISION})
        now = _now()
        self.session.execute(text("""
            insert into stroke_workers (name, model_revision, device, first_seen_at, last_seen_at)
            values (:n, :r, :d, :now, :now)
            on conflict (name) do update set model_revision = excluded.model_revision, device = excluded.device,
                last_seen_at = excluded.last_seen_at
            where stroke_workers.last_seen_at < :stale or stroke_workers.model_revision <> excluded.model_revision"""),
            {"n": who.name, "r": who.model_revision, "d": who.device or None, "now": now, "stale": now - TOUCH_EVERY})

    def heartbeat(self, who: Worker, job_id: int | None, lease_token: str | None) -> bool:
        """True while the worker still holds the job it names (or names none)."""
        self._seen(who)
        if job_id is None:
            return True
        now = _now()
        held = self.session.execute(update(WritingOrder).where(
            WritingOrder.id == job_id, WritingOrder.status == St.RUNNING.value, WritingOrder.lease_token == (lease_token or ""),
            WritingOrder.started_at > now - MAX_RUN).values(lease_until=now + LEASE).execution_options(synchronize_session=False))
        return held.rowcount == 1

    # ---- claim
    def _release_expired(self) -> None:
        """A machine that went away: its job goes back to the queue, or fails after MAX_ATTEMPTS."""
        gone = (WritingOrder.status == St.RUNNING.value, WritingOrder.model_revision == MODEL_REVISION,
                or_(WritingOrder.lease_until.is_(None), WritingOrder.lease_until < _now()))
        for job in self.session.scalars(select(WritingOrder).where(*gone).with_for_update(skip_locked=True)):
            job.lease_token = job.lease_until = None
            if job.attempts >= MAX_ATTEMPTS:
                job.status, job.error, job.finished_at = St.FAILED.value, "WORKER_LOST", _now()
            else:
                job.status = St.PENDING.value
        self.session.flush()

    def _wanted(self, job: WritingOrder) -> tuple[Sketch, None] | tuple[None, str]:
        """The sketch, when its order can still use the answer. An older version is not refused here: saving a newer one
        cancelled its job, so a job it has now was asked for again (finalize / retry on that version)."""
        sketch = self.session.get(Sketch, job.sketch_id)
        order = self.session.get(Order, sketch.order_id)
        if sketch.is_final or order.order_status != OrderStatus.ACCEPTED:
            return None, "NOT_NEEDED"
        if not enabled_for(self.session, order):
            return None, "TURNED_OFF"
        return sketch, None

    def _document(self, sketch: Sketch) -> dict[str, Any]:
        from app.services.sketches import SketchService                      # that module calls this one on every save
        return SketchService(self.session, None, self.storage).document_of(sketch)

    def claim(self, who: Worker) -> dict[str, Any] | None:
        self._seen(who)
        self._release_expired()
        while True:
            job = self.session.scalar(select(WritingOrder).where(
                WritingOrder.status == St.PENDING.value, WritingOrder.model_revision == MODEL_REVISION)
                .order_by(WritingOrder.queued_at, WritingOrder.id).limit(1).with_for_update(skip_locked=True))
            if job is None:
                return None
            sketch, why = self._wanted(job)
            if sketch is None:
                job.status, job.error, job.finished_at = St.CANCELLED.value, why, _now()
                self.session.flush()
                continue
            try:
                document = self._document(sketch)
            except AppError as exc:
                if exc.status >= 500:                                   # storage is down: the job waits, nothing is lost
                    raise
                job.status, job.error, job.finished_at = St.FAILED.value, exc.code, _now()
                self.session.flush()
                continue
            now = _now()
            job.status, job.worker_name, job.attempts = St.RUNNING.value, who.name, job.attempts + 1
            job.lease_token, job.lease_until, job.started_at = secrets.token_urlsafe(32), now + LEASE, now
            self.session.flush()
            return {"id": job.id, "lease_token": job.lease_token, "source_sha256": job.source_sha256,
                    "document": for_worker(document), "want_ink": wants_ink(self.session.get(Order, sketch.order_id))}

    # ---- answers
    def _held(self, job_id: int, lease_token: str, source_sha256: str) -> WritingOrder:
        job = self.session.scalar(select(WritingOrder).where(WritingOrder.id == job_id).with_for_update())
        if job is None:
            raise AppError(404, "STROKE_JOB_NOT_FOUND", "Không tìm thấy việc xếp thứ tự nét.")
        if (job.status != St.RUNNING.value or job.source_sha256 != source_sha256
                or not secrets.compare_digest((job.lease_token or "").encode(), lease_token.encode())):
            raise AppError(409, "STROKE_JOB_LOST", "Việc này không còn thuộc về máy đang gửi (đã có bản phác thảo mới, đã huỷ hoặc "
                                                   "đã giao lại).")
        return job

    def _close(self, job: WritingOrder, status: St, error: str | None = None) -> None:
        job.status, job.error, job.finished_at = status.value, error, _now()
        job.lease_token = job.lease_until = None
        self.session.flush()

    def _keep_ink(self, job: WritingOrder, document: dict[str, Any], ink: dict[str, Any]) -> None:
        """InkSight's own strokes are stored apart from the sketch, with a picture for the Staff. The order found (level 1) is
        worth keeping without them, so an error here is only logged."""
        from app.services import ink_version
        from app.services.sketches import SketchService
        from app.services.stroke_ai import trajectory as tj, watermark
        try:
            with self.session.begin_nested():
                sketch = self.session.get(Sketch, job.sketch_id)
                order = self.session.get(Order, sketch.order_id)
                if not wants_ink(order) or self.storage is None:
                    return
                regions = SketchService(self.session, None, self.storage).regions_of(sketch)
                new, stats, _ = ink_version.build(document, job.result, ink, regions)
                base = f"orders/{order.id}/stroke-order/{job.id}"
                if stats["used"]:
                    stats["previews"] = []
                    for n, page in enumerate(geo.to_pages(new), start=1):
                        path = f"{base}/ink_p{n}.png"
                        self.storage.write(path, watermark.apply_bytes(tj.render_preview(page), order.code, fmt="png"), "image/png")
                        stats["previews"].append(path)
                    self.storage.write(f"{base}/ink.json", geo.dumps(ink), "application/json")
                    job.ink_uri = f"{base}/ink.json"
                job.stats = {**job.stats, "ink": stats}
                self.session.flush()
        except Exception:                                        # noqa: BLE001
            log.exception("stroke order: the strokes of job %s could not be kept", job.id)

    def take_result(self, who: Worker, job_id: int, lease_token: str, source_sha256: str, result: dict[str, Any],
                    ink: dict[str, Any] | None = None) -> WritingOrder:
        """A wrong answer closes the job as FAILED (with the reason) instead of raising: the record must be saved."""
        self._seen(who)
        job = self._held(job_id, lease_token, source_sha256)
        document = self._document(self.session.get(Sketch, job.sketch_id))
        try:
            lines_kept: dict[tuple[int, str], str | None] = {}
            new = apply_result(document, result, lines_kept)
        except Rejected as exc:
            log.warning("stroke order: job %s from %s refused: %s", job.id, who.name, exc)
            self._close(job, St.FAILED, f"REJECTED {exc}"[:500])
            return job
        ms = round((_now() - job.started_at).total_seconds() * 1000)
        job.result, job.stats = _kept(document, result, ms, new, lines_kept)
        self._close(job, St.READY)
        if ink is not None:
            self._keep_ink(job, document, ink)
        return job

    def take_failure(self, who: Worker, job_id: int, lease_token: str, source_sha256: str, error: str) -> WritingOrder:
        self._seen(who)
        job = self._held(job_id, lease_token, source_sha256)
        self._close(job, St.FAILED, f"WORKER {error}"[:500])
        return job
