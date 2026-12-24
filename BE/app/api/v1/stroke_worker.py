"""The calls of the GPU machine that finds the stroke order (`stroke_worker/`). It has its own key (STROKE_WORKER_KEY), which
opens nothing else; no login opens these routes. The machine calls out, the backend never calls it."""
import hmac
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from app.api.deps import SessionDep
from app.api.schemas import ErrorOut
from app.api.v1.orders import optional_storage
from app.core.config import get_settings
from app.core.errors import AppError
from app.integrations.storage import ObjectStorage
from app.services.writing_order import Worker, WritingOrderQueue

PREFIX = "/stroke-worker"


def worker_key(authorization: Annotated[str | None, Header()] = None) -> None:
    expected = (get_settings().stroke_worker_key or "").strip()
    if not expected:
        raise AppError(503, "STROKE_WORKER_NOT_CONFIGURED", "Máy chủ chưa đặt khoá cho máy GPU (STROKE_WORKER_KEY).")
    scheme, _, given = (authorization or "").partition(" ")
    if not (hmac.compare_digest(given.strip().encode(), expected.encode()) and scheme.lower() == "bearer"):
        raise AppError(401, "INVALID_STROKE_WORKER_KEY", "Khoá của máy GPU không đúng.")


router = APIRouter(prefix=PREFIX, tags=["Stroke worker"], dependencies=[Depends(worker_key)],
                   responses={401: {"model": ErrorOut, "description": "INVALID_STROKE_WORKER_KEY"},
                              503: {"model": ErrorOut, "description": "STROKE_WORKER_NOT_CONFIGURED"}})
StorageDep = Annotated[ObjectStorage | None, Depends(optional_storage)]
LOST = {404: {"model": ErrorOut, "description": "STROKE_JOB_NOT_FOUND"},
        409: {"model": ErrorOut, "description": "STROKE_JOB_LOST / MODEL_REVISION_MISMATCH"}}
StrokeId = Annotated[str, Field(min_length=1, max_length=24)]
Place = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]
JobId = Annotated[int, Field(ge=1, le=2**63 - 1)]


class WorkerIn(BaseModel):
    worker: str = Field(pattern=r"^[\w.\-]{1,80}$")
    model: str = Field(max_length=80)
    model_revision: str = Field(max_length=64)
    device: str | None = Field(default=None, max_length=80)

    def who(self) -> Worker:
        return Worker(self.worker, self.model, self.model_revision, self.device)


class HeartbeatIn(WorkerIn):
    job_id: JobId | None = None
    lease_token: str | None = Field(default=None, max_length=64)


class HeartbeatOut(BaseModel):
    ok: bool = True
    holds_job: bool = Field(description="false: việc đang làm đã bị huỷ hoặc giao cho máy khác")


class StrokeJob(BaseModel):
    id: int
    lease_token: str
    source_sha256: str
    document: dict[str, Any] = Field(description="Chỉ nét, từ và id; không có tên, địa chỉ, chữ hay ảnh của khách")
    want_ink: bool = Field(description="true: gửi kèm nét của chính InkSight (`ink`), cho đơn OT-1 chế độ ASSISTED")


class ClaimOut(BaseModel):
    job: StrokeJob | None


class WordOrderIn(BaseModel):
    page: int = Field(ge=1, le=1000)
    word: str = Field(min_length=1, max_length=24)
    status: Literal["APPLIED", "KEPT"]
    reason: str | None = Field(default=None, max_length=40)
    distance: float | None = Field(default=None, allow_inf_nan=False)
    covered: float | None = Field(default=None, allow_inf_nan=False)
    unclear: int = Field(default=0, ge=0, le=100_000)
    unmatched: int = Field(default=0, ge=0, le=100_000)
    order: list[StrokeId] = Field(default_factory=list, max_length=5000)
    reversed: list[StrokeId] = Field(default_factory=list, max_length=5000)
    lines: list[Annotated[list[tuple[StrokeId, Place, Place]], Field(min_length=1, max_length=2000)]] | None = Field(
        default=None, max_length=2000, description="Nét bút sau khi cắt và nối: mỗi đoạn là [id nét, từ, đến], tính theo điểm của nét")


class StrokeOrderIn(BaseModel):
    format: str = Field(max_length=40)
    words: list[WordOrderIn] = Field(max_length=20_000)


Millimetres = Annotated[float, Field(ge=-1000, le=2000, allow_inf_nan=False)]


class WordInkIn(BaseModel):
    page: int = Field(ge=1, le=1000)
    word: str = Field(min_length=1, max_length=24)
    strokes: list[Annotated[list[tuple[Millimetres, Millimetres]], Field(min_length=2, max_length=2000)]] = Field(max_length=200)


class InkIn(BaseModel):
    format: str = Field(max_length=40)
    words: list[WordInkIn] = Field(max_length=20_000)


class JobAnswerIn(WorkerIn):
    lease_token: str = Field(max_length=64)
    source_sha256: str = Field(max_length=64)


class ResultIn(JobAnswerIn):
    result: StrokeOrderIn
    ink: InkIn | None = None


class FailIn(JobAnswerIn):
    error: str = Field(max_length=500)


class JobStateOut(BaseModel):
    status: str = Field(description="READY: đã nhận; FAILED: không dùng, xem `error`")
    error: str | None = None


def _queue(session: SessionDep, storage: StorageDep) -> WritingOrderQueue:
    return WritingOrderQueue(session, storage)


Queue = Annotated[WritingOrderQueue, Depends(_queue)]


@router.post("/heartbeat", response_model=HeartbeatOut, summary="Máy GPU báo còn sống; đang làm việc nào thì gia hạn việc đó")
def heartbeat(body: HeartbeatIn, queue: Queue) -> HeartbeatOut:
    return HeartbeatOut(holds_job=queue.heartbeat(body.who(), body.job_id, body.lease_token))


@router.post("/claim", response_model=ClaimOut, summary="Máy GPU nhận một việc xếp thứ tự nét (null = hết việc)")
def claim(body: WorkerIn, queue: Queue) -> ClaimOut:
    return ClaimOut(job=queue.claim(body.who()))


@router.post("/jobs/{job_id}/result", response_model=JobStateOut, responses=LOST,
             summary="Máy GPU gửi thứ tự và chiều nét tìm được; máy chủ kiểm tra lại từng nét rồi mới nhận")
def result(job_id: JobId, body: ResultIn, queue: Queue) -> JobStateOut:
    job = queue.take_result(body.who(), job_id, body.lease_token, body.source_sha256, body.result.model_dump(),
                            body.ink.model_dump() if body.ink else None)
    return JobStateOut(status=job.status, error=job.error)


@router.post("/jobs/{job_id}/fail", response_model=JobStateOut, responses=LOST, summary="Máy GPU báo không làm được việc này")
def fail(job_id: JobId, body: FailIn, queue: Queue) -> JobStateOut:
    job = queue.take_failure(body.who(), job_id, body.lease_token, body.source_sha256, body.error)
    return JobStateOut(status=job.status, error=job.error)
