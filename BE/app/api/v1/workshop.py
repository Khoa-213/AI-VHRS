"""Workshop side: order queue and intake, sketches, quotations.

READ endpoints are open to STAFF and MANAGER; every WRITE endpoint is STAFF only (MANAGER gets 403: Manager assigns,
approves price adjustments and manages the workshop, see api/v1/manager*.py). STAFF act on orders assigned to them
(plus the unassigned SUBMITTED pool); MANAGER reads every order that has left DRAFT. CUSTOMER, TECHNICAL_STAFF and
ADMIN get 403. Another Staff's order answers 404.
"""
import logging
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel

from app.api.deps import SessionDep, client_ip, require_roles
from app.api.order_schemas import InputOut
from app.api.delivery_schemas import PickupConfirmIn
from app.api.order_schemas import OrderOut
from app.api.ops_schemas import JobOut, PaymentOut
from app.api.photo_schemas import WorkshopPhotoOut
from app.api.schemas import ErrorOut, Page
from app.api.staff_schemas import (QuotationCustomerOut, QuoteRevisionOut, SketchForCustomer, AcceptIn, AdjustIn, CustomerSketchOut, FileLinkOut, OptionSummary, QuotationCreateIn, QuotationOut, RejectIn,
                                   RequestInfoIn, SketchDetailOut, SketchGenerateIn, SketchManualIn, SketchOut,
                                   SketchPatchIn, StaffStrokeEditIn, StaffStrokeEditOut, WorkshopInputOut,
                                   WorkshopOrderDetail, WorkshopOrderRow,
                                   RegionEditIn, SketchBackdropOut, SketchCompareOut, SketchRegionOut, StrokeOrderOut)
from app.api.v1.orders import optional_storage
from app.integrations.storage import ObjectStorage
from app.models.account import Account, RoleCode
from app.models.order import Order, OrderStatus
from app.models.sketch import Quotation, Sketch
from app.core.errors import AppError
from app.services import audit, material_profiles
from app.services import sketch_geometry as geo
from app.repositories.workshop import QuotationRepository, SketchRepository
from app.repositories.ops import JobRepository
from app.services.acceptance import workshop_photos
from app.services.certificates import CertificateService
from app.services.delivery import PickupService
from app.services.payments import PaymentService
from app.services.workshop_access import WorkshopAccess
from app.services.quotations import CustomerQuoteService, QuotationService, option_summaries, revision_info
from app.services.sketches import SketchService
from app.services.sketch_work import SketchWorkService, inputs_hash
from app.core.ratelimit import rate_limit
from app.services.staff_orders import StaffOrderService
from app.services.studio import studio_for_order
from app.services.ai.assistant import order_assistant_log

log = logging.getLogger(__name__)

router = APIRouter(prefix="/workshop", tags=["Workshop"])
WorkshopDep = Annotated[Account, Depends(require_roles(RoleCode.STAFF.value, RoleCode.MANAGER.value))]
StorageDep = Annotated[ObjectStorage | None, Depends(optional_storage)]
# Every write on an order (accept / reject / sketch / quotation / send) belongs to STAFF. The MANAGER may read all
# orders but only assigns, approves price adjustments and runs the workshop: separation of duties (BR-02, BR-09).
STAFF_ONLY = [Depends(require_roles(RoleCode.STAFF.value))]
_IMAGES = {"ORIGINAL_IMAGE", "HANDWRITING_SAMPLE"}


def _orders(session: SessionDep, actor: WorkshopDep, request: Request, storage: StorageDep) -> StaffOrderService:
    return StaffOrderService(session, actor, storage, client_ip(request))


def _sketches(session: SessionDep, actor: WorkshopDep, request: Request, storage: StorageDep) -> SketchService:
    return SketchService(session, actor, storage, client_ip(request))


def _quotes(session: SessionDep, actor: WorkshopDep, request: Request, storage: StorageDep) -> QuotationService:
    return QuotationService(session, actor, storage, client_ip(request))


Orders = Annotated[StaffOrderService, Depends(_orders)]
Sketches = Annotated[SketchService, Depends(_sketches)]
Quotes = Annotated[QuotationService, Depends(_quotes)]


def _row(order: Order, customer_name: str) -> WorkshopOrderRow:
    out = WorkshopOrderRow.model_validate(order)
    out.customer_name = customer_name
    return out


def sketch_out(row: Sketch, previews: list[str] | None = None, warnings: list[str] | None = None,
               svc: SketchService | None = None) -> SketchOut:
    out = SketchOut.model_validate(row)
    out.preview_urls, out.warnings = previews or [], warnings or []
    if svc is not None:
        out.image_urls, out.trajectory_url = svc.image_urls(row), svc.trajectory_url(row)
        out.region_counts = region_counts(svc.regions_of(row))
        out.preview_tier = material_profiles.preview_tier(svc.session, row)
    return out


def region_counts(regions) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in regions:
        counts[r.label] = counts.get(r.label, 0) + 1
    return counts


def quotation_out(q: Quotation) -> QuotationOut:
    out = QuotationOut.model_validate(q)
    out.options = [OptionSummary(**o) for o in option_summaries(q)]
    out.has_pdf = bool(q.file_url)
    return out


# ---- queue & intake -------------------------------------------------------------------------------
@router.get("/orders", response_model=Page[WorkshopOrderRow],
            summary="UC-23 Hàng đợi đơn (Staff: được giao + pool chưa ai nhận; Manager: toàn xưởng)")
def list_orders(svc: Orders, status_filter: Annotated[list[OrderStatus] | None, Query(alias="status")] = None,
                order_type: str | None = None, eta_before: date | None = None, unassigned: bool = False,
                q: Annotated[str | None, Query(max_length=100, description="Mã đơn hoặc tên khách")] = None,
                mine: Annotated[bool, Query(description="Chỉ đơn đang giao cho chính tôi")] = False,
                order_ids: Annotated[list[int] | None, Query(max_length=200, description="Chỉ các đơn này")] = None,
                page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)) -> Page[WorkshopOrderRow]:
    rows, total = svc.list(statuses=status_filter, order_type=order_type, eta_before=eta_before,
                           unassigned_only=unassigned, q=q, page=page, page_size=page_size, mine=mine, order_ids=order_ids)
    return Page(items=[_row(o, n) for o, n in rows], total=total, page=page, page_size=page_size)


class QueueCountsOut(BaseModel):
    pool: int
    mine: dict[str, int]


@router.get("/queue-counts", response_model=QueueCountsOut,
            summary="UC-23 Số đơn trong pool và số đơn của tôi theo trạng thái",
            description="SD-08: web đã gọi endpoint này từ trước; khi chưa có, mỗi lần mở hàng đợi web tải toàn bộ đơn rồi tự "
                        "đếm. `pool`: đơn `SUBMITTED` chưa ai nhận. `mine`: đơn đang giao cho người gọi, theo `order_status`.")
def queue_counts(svc: Orders) -> QueueCountsOut:
    pool, mine = svc.queue_counts()
    return QueueCountsOut(pool=pool, mine=mine)


@router.get("/orders/{order_id}", response_model=WorkshopOrderDetail,
            summary="Chi tiết đơn: nội dung khách gửi, ảnh (liên kết 10 phút), cảnh báo chất lượng")
def get_order(order_id: int, svc: Orders, session: SessionDep) -> WorkshopOrderDetail:
    order, name, inputs, urls = svc.detail(order_id)
    out = WorkshopOrderDetail.model_validate(order)
    out.customer_name = name
    for row in inputs:
        item = WorkshopInputOut.model_validate(InputOut.model_validate(row).model_dump())
        item.confirmed = row.kind.value not in _IMAGES or row.quality_result is not None
        item.file_url = urls.get(row.id)
        out.inputs.append(item)
    out.warnings = ["IMAGE_QUALITY_LOW"] if any(i.is_quality_warning for i in out.inputs) else []
    final = SketchRepository(session).final(order.id)
    live = QuotationRepository(session).live(order.id)
    out.final_sketch_version, out.open_quotation_id = (final.version if final else None), (live.id if live else None)
    return out


@router.post("/orders/{order_id}/claim", dependencies=STAFF_ONLY, response_model=WorkshopOrderRow,
             summary="FR-12 Staff tự nhận đơn trong pool (nguyên tử: chỉ một người nhận được)")
def claim(order_id: int, svc: Orders) -> WorkshopOrderRow:
    return _row(svc.claim(order_id), "")


@router.post("/orders/{order_id}/accept", dependencies=STAFF_ONLY, response_model=WorkshopOrderRow, summary="UC-24 Tiếp nhận (SUBMITTED → ACCEPTED)")
def accept(order_id: int, body: AcceptIn, svc: Orders, sketches: Sketches) -> WorkshopOrderRow:
    order = svc.accept(order_id, body.staff_id)
    # V2, D2: the customer's working sketch becomes official version v1 as it is (no new generation). A failure here (storage
    # down, the U8 line has no room...) never blocks the intake: the Staff still generate / upload as before, and it is logged.
    if order.current_sketch_revision_id is not None:
        try:
            with sketches.session.begin_nested():
                sketches.adopt_customer_revision(order)
        except AppError as exc:
            log.warning("order %s: customer sketch not adopted (%s)", order.id, exc.code)
            audit.record(sketches.session, actor_id=sketches.actor.id, action="SKETCH_ADOPT_FAILED", entity_type="order",
                         entity_id=order.id, new={"code": exc.code, "revision_id": order.current_sketch_revision_id})
    return _row(order, "")


@router.post("/orders/{order_id}/reject", dependencies=STAFF_ONLY, response_model=WorkshopOrderRow,
             summary="UC-24 Từ chối kèm lý do (SUBMITTED → REJECTED)")
def reject(order_id: int, body: RejectIn, svc: Orders) -> WorkshopOrderRow:
    return _row(svc.reject(order_id, body.reason, body.note, body.staff_id), "")


@router.post("/orders/{order_id}/request-info", dependencies=STAFF_ONLY, response_model=WorkshopOrderRow,
             summary="UC-24 Yêu cầu khách bổ sung (SUBMITTED → NEED_INFO)")
def request_info(order_id: int, body: RequestInfoIn, svc: Orders) -> WorkshopOrderRow:
    return _row(svc.request_info(order_id, body.note, body.staff_id), "")


# ---- sketches -------------------------------------------------------------------------------------
@router.post("/orders/{order_id}/sketches/generate", dependencies=STAFF_ONLY, response_model=SketchOut, status_code=status.HTTP_201_CREATED,
             summary="UC-25 Chạy AI tạo phác thảo (OT-1: phục dựng nét từ ảnh; OT-3: sinh nét từ font một nét)",
             responses={422: {"description": "AI_TYPE_UNSUPPORTED (OT-2), UNSUPPORTED_CHARS, NO_STROKES_FOUND, ..."}})
def generate_sketch(order_id: int, body: SketchGenerateIn, svc: Sketches) -> SketchOut:
    row, warnings = svc.generate(order_id, paper_size=body.paper_size, approach_note=body.approach_note, seed=body.seed)
    return sketch_out(row, svc.preview_urls(row), warnings, svc)


@router.post("/orders/{order_id}/sketches", dependencies=STAFF_ONLY, response_model=SketchOut, status_code=status.HTTP_201_CREATED,
             summary="UC-25 Lưu quỹ đạo đã chỉnh sửa / vẽ tay thành phiên bản mới")
def create_manual_sketch(order_id: int, body: SketchManualIn, svc: Sketches) -> SketchOut:
    row = svc.create_manual(order_id, body.trajectory, body.approach_note,
                            body.suggested_complexity.value if body.suggested_complexity else None, body.base_version)
    return sketch_out(row, svc.preview_urls(row), None, svc)


def _sent_sketch(order_id: int, session: SessionDep, actor: WorkshopDep, storage: StorageDep):
    """The customer's working sketch of an order the caller may read (Manager: any sent order; Staff: theirs and the pool)."""
    order = WorkshopAccess(session, actor).order(order_id)
    work = SketchWorkService(session, actor, storage)
    return order, work, work.sent_sketch(order)


@router.get("/orders/{order_id}/customer-sketch", response_model=CustomerSketchOut | None,
            summary="Phác thảo khách gửi kèm đơn (vẽ trên giấy, bút, mực của đơn); null: đơn gửi không kèm phác thảo",
            responses={404: {"description": "ORDER_NOT_FOUND"}, 503: {"description": "STORAGE_NOT_CONFIGURED"}})
def customer_sketch(order_id: int, session: SessionDep, actor: WorkshopDep, storage: StorageDep) -> CustomerSketchOut | None:
    order, _, sent = _sent_sketch(order_id, session, actor, storage)
    if sent is None:
        return None
    rev, doc = sent
    return CustomerSketchOut(revision_id=rev.id, pages=len(geo.to_pages(doc)),
                             preview_url=f"/api/v1/workshop/orders/{order.id}/customer-sketch/preview",
                             inputs_changed=bool(rev.inputs_hash) and rev.inputs_hash != inputs_hash(session, order),
                             created_at=rev.created_at)


@router.get("/orders/{order_id}/customer-sketch/preview", response_class=Response,
            responses={200: {"content": {"image/jpeg": {}}},
                       404: {"description": "ORDER_NOT_FOUND / SKETCH_NOT_GENERATED / PAGE_NOT_FOUND"}},
            dependencies=[Depends(rate_limit("sketch_preview", 60, 60))],
            summary="Ảnh một trang của phác thảo khách gửi (màu mực, độ rộng nét, mặt giấy của đơn; có dấu AI)")
def customer_sketch_preview(order_id: int, session: SessionDep, actor: WorkshopDep, storage: StorageDep,
                            page: Annotated[int, Query(ge=1, le=20)] = 1) -> Response:
    order, work, sent = _sent_sketch(order_id, session, actor, storage)
    if sent is None:
        raise AppError(404, "SKETCH_NOT_GENERATED", "Đơn được gửi không kèm phác thảo.")
    return Response(work.render(order, sent[1], page), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/orders/{order_id}/sketches", response_model=list[SketchOut], summary="Các phiên bản phác thảo")
def list_sketches(order_id: int, svc: Sketches) -> list[SketchOut]:
    return [sketch_out(r, svc=svc) for r in svc.list(order_id)]


@router.get("/orders/{order_id}/sketches/compare", response_model=SketchCompareOut, response_model_by_alias=True,
            summary="U2 So sánh hai phiên bản phác thảo: chỉ số, nét thêm / bỏ từng trang (ảnh chồng màu), vùng đổi nhãn",
            responses={404: {"description": "SKETCH_NOT_FOUND"}, 422: {"description": "SAME_VERSION"}})
def compare_sketches(order_id: int, svc: Sketches, from_version: Annotated[int, Query(ge=1)],
                     to_version: Annotated[int, Query(ge=1)]) -> SketchCompareOut:
    return SketchCompareOut.model_validate(svc.compare(order_id, from_version, to_version))


@router.get("/orders/{order_id}/sketch-backdrops", response_model=list[SketchBackdropOut],
            summary="Ảnh nền cho trình sửa phác thảo: ảnh của khách đặt đúng chỗ engine OT-1 v2 đặt trên trang (ảnh n -> trang n)",
            responses={409: {"description": "BACKDROP_NOT_AVAILABLE (không phải OT-1, hoặc engine không phải v2)"},
                       503: {"description": "STORAGE_NOT_CONFIGURED"}})
def sketch_backdrops(order_id: int, svc: Sketches,
                     paper_size: Annotated[str, Query(pattern=r"^(A4|A5|A6|[0-9]{2,3}(\.5)?x[0-9]{2,3}(\.5)?)$",
                                                     description="0040: the sheet of the pages, A4 / A5 / A6 or WxH mm")]) -> list[SketchBackdropOut]:
    return [SketchBackdropOut.model_validate(b) for b in svc.backdrops(order_id, paper_size)]


@router.get("/orders/{order_id}/sketches/{version}", response_model=SketchDetailOut,
            summary="Một phiên bản: quỹ đạo đầy đủ + liên kết ảnh xem trước từng trang")
def get_sketch(order_id: int, version: int, svc: Sketches) -> SketchDetailOut:
    row, data, previews = svc.detail(order_id, version)
    out = SketchDetailOut.model_validate({**sketch_out(row, previews, None, svc).model_dump(), "trajectory": data})
    out.regions = [SketchRegionOut.model_validate(r) for r in svc.regions_of(row)]
    out.document = svc.document_of(row)
    out.edit_summary = geo.edit_summary(out.document)
    return out


@router.post("/orders/{order_id}/sketches/{version}/edit", dependencies=STAFF_ONLY, response_model=StaffStrokeEditOut,
             status_code=status.HTTP_201_CREATED,
             summary="V2 H Sửa nét bằng Geometry Engine (cùng lệnh / giới hạn với khách) → phiên bản mới, nét ngoài vùng chọn giữ nguyên",
             responses={409: {"description": "SKETCH_VERSION_CONFLICT / ORDER_NOT_ACCEPTED / GEOMETRY_TAMPERED"},
                        404: {"description": "STROKE_NOT_FOUND / WORD_NOT_FOUND / LINE_NOT_FOUND / PARAGRAPH_NOT_FOUND / "
                                             "SKETCH_NOT_FOUND"},
                        422: {"description": "EDIT_OUT_OF_RANGE / EDIT_OUTSIDE_PAPER / EMPTY_SELECTION / INVALID_EDIT ..."}})
def edit_sketch_strokes(order_id: int, version: int, body: StaffStrokeEditIn, svc: Sketches) -> StaffStrokeEditOut:
    row, report = svc.edit_strokes(order_id, version, op=body.op, stroke_ids=body.stroke_ids, word_ids=body.word_ids,
                                   params=body.params, note=body.note.strip(), line_ids=body.line_ids,
                                   paragraph_ids=body.paragraph_ids)
    return StaffStrokeEditOut.model_validate({**sketch_out(row, svc.preview_urls(row), None, svc).model_dump(),
                                              "report": report})


@router.get("/orders/{order_id}/sketches/{version}/regions", response_model=list[SketchRegionOut],
            summary="U4 Các vùng phục dựng của một phiên bản (OT-1): nhãn ORIGINAL / RESTORED / INFERRED, độ tin cậy")
def list_regions(order_id: int, version: int, svc: Sketches) -> list[SketchRegionOut]:
    return [SketchRegionOut.model_validate(r) for r in svc.regions(order_id, version)]


@router.post("/orders/{order_id}/sketches/{version}/regions/{region_id}/edit", dependencies=STAFF_ONLY,
             response_model=SketchOut, status_code=status.HTTP_201_CREATED,
             summary="U4 Sửa đúng một vùng (vẽ lại / viết chữ / xoá) → phiên bản mới, các vùng khác giữ nguyên nét",
             responses={409: {"description": "SKETCH_VERSION_CONFLICT / INFERRED_NOT_ALLOWED / ORDER_NOT_ACCEPTED"},
                        404: {"description": "REGION_NOT_FOUND"},
                        422: {"description": "INVALID_REGION_STROKES / INVALID_REGION_TEXT / NO_CONTENT"}})
def edit_region(order_id: int, version: int, region_id: int, body: RegionEditIn, svc: Sketches) -> SketchOut:
    row = svc.edit_region(order_id, version, region_id, action=body.action, note=body.note.strip(),
                          strokes=body.strokes, label=body.label, text=body.text, font=body.font)
    return sketch_out(row, svc.preview_urls(row), None, svc)


@router.patch("/orders/{order_id}/sketches/{version}", dependencies=STAFF_ONLY, response_model=SketchOut,
              summary="Sửa ghi chú cách làm / độ phức tạp đề xuất")
def patch_sketch(order_id: int, version: int, body: SketchPatchIn, svc: Sketches) -> SketchOut:
    return sketch_out(svc.patch(order_id, version, body.model_dump(exclude_unset=True)), svc=svc)


@router.post("/orders/{order_id}/sketches/{version}/finalize", dependencies=STAFF_ONLY, response_model=SketchOut,
             summary="Chốt phiên bản này là bản gửi khách / dùng sản xuất",
             description="Trả về phiên bản thật sự được chốt. Khi máy GPU đã xếp xong thứ tự nét, đó là một phiên bản mới (cùng "
                         "hình, khác thứ tự và chiều nét). `409 STROKE_ORDER_PENDING`: máy đang xếp, gọi lại sau "
                         "`details.retry_after_seconds` giây hoặc gửi `skip_stroke_order=true` để chốt ngay với thứ tự hiện có.",
             responses={409: {"model": ErrorOut, "description": "STROKE_ORDER_PENDING / ORDER_NOT_ACCEPTED / INFERRED_NOT_ALLOWED / "
                                                                "FAITHFUL_NEEDS_REGIONS"}})
def finalize_sketch(order_id: int, version: int, svc: Sketches,
                    skip_stroke_order: Annotated[bool, Query(description="Chốt ngay, không chờ xếp thứ tự nét")] = False) -> SketchOut:
    return sketch_out(svc.finalize(order_id, version, skip_stroke_order=skip_stroke_order), svc=svc)


@router.get("/orders/{order_id}/sketches/{version}/stroke-order", response_model=StrokeOrderOut,
            summary="Trạng thái xếp thứ tự nét giống người viết của một phiên bản")
def stroke_order(order_id: int, version: int, svc: Sketches) -> StrokeOrderOut:
    return StrokeOrderOut(**svc.stroke_order(order_id, version))


@router.post("/orders/{order_id}/sketches/{version}/stroke-order/retry", dependencies=STAFF_ONLY, response_model=StrokeOrderOut,
             summary="Yêu cầu xếp lại thứ tự nét (trước khi chốt); thời gian chờ tính lại từ đầu",
             responses={409: {"model": ErrorOut, "description": "SKETCH_ALREADY_FINAL / STROKE_ORDER_NOT_APPLICABLE / ORDER_NOT_ACCEPTED"}})
def retry_stroke_order(order_id: int, version: int, svc: Sketches) -> StrokeOrderOut:
    return StrokeOrderOut(**svc.retry_stroke_order(order_id, version))


@router.post("/orders/{order_id}/sketches/{version}/stroke-order/adopt", dependencies=STAFF_ONLY, response_model=SketchOut,
             status_code=status.HTTP_201_CREATED,
             summary="Dùng bản do InkSight vẽ: lưu thành phiên bản mới (chưa chốt); chỉ đơn OT-1 chế độ hỗ trợ",
             responses={409: {"model": ErrorOut, "description": "INKSIGHT_NOT_ALLOWED / INKSIGHT_NOT_AVAILABLE / SKETCH_VERSION_CONFLICT / "
                                                                "ORDER_NOT_ACCEPTED"}})
def adopt_ink(order_id: int, version: int, svc: Sketches) -> SketchOut:
    return sketch_out(svc.adopt_ink(order_id, version), svc=svc)


# ---- quotations -----------------------------------------------------------------------------------
@router.post("/orders/{order_id}/quotations", dependencies=STAFF_ONLY, response_model=QuotationOut, status_code=status.HTTP_201_CREATED,
             summary="UC-26 Lập báo giá từ Pricing Engine (cần phác thảo đã chốt, BR-22)")
def create_quotation(order_id: int, body: QuotationCreateIn, svc: Quotes) -> QuotationOut:
    return quotation_out(svc.create(
        order_id, complexity=body.complexity.value if body.complexity else None, char_count=body.char_count,
        options=[o.model_dump() for o in body.options] if body.options else None, eta=body.eta,
        revision_reason=body.revision_reason))


@router.get("/orders/{order_id}/quotations", response_model=list[QuotationOut], summary="Các phiên bản báo giá của đơn")
def list_quotations(order_id: int, svc: Quotes) -> list[QuotationOut]:
    return [quotation_out(q) for q in svc.list_for_order(order_id)]


@router.get("/orders/{order_id}/material-suggestions",
            summary="Các tổ hợp giấy-bút-mực Staff còn có thể đề xuất (giữ lựa chọn của khách, đúng luật tương thích)")
def material_suggestions(order_id: int, svc: Quotes,
                         paper_type_id: Annotated[int | None, Query(description="chỉ tổ hợp có giấy này")] = None,
                         pen_type_id: Annotated[int | None, Query(description="chỉ tổ hợp có bút này")] = None,
                         size: Annotated[Literal["A4", "A5", "A6", "A7", "A8", "B5", "B6", "DL", "SQ150"] | None, Query(description="khổ giấy")] = None,
                         surface: Annotated[Literal["PLAIN", "ART", "GLOSSY", "COATED", "CARD", "OTHER"] | None,
                                            Query(description="mặt giấy")] = None,
                         limit: Annotated[int, Query(ge=1, le=500)] = 200,
                         offset: Annotated[int, Query(ge=0)] = 0) -> dict:
    return svc.material_candidates(order_id, limit, offset, paper_type_id=paper_type_id, pen_type_id=pen_type_id,
                                   size=size, surface=surface)


@router.get("/quotations/{quotation_id}", response_model=QuotationOut, summary="Chi tiết báo giá",
            description=("Ngoài các trường của danh sách, có thêm các khối giống bản của khách (`GET /orders/{id}/quotation`): "
                         "`pdf_url`, `sketch` (ảnh, ghi chú, vùng phục dựng OT-1, mức xem trước), `revision`, `note`, "
                         "`ai_notice`. Các route khác trả các trường này là null."))
def get_quotation(quotation_id: int, svc: Quotes) -> QuotationOut:
    data = svc.detail(quotation_id)
    q, sketch = data["quotation"], data["sketch"]
    view = CustomerQuoteService(svc.session, svc.actor, svc.storage)      # only its read helpers: storage + session
    pdf, previews = view.asset_urls(q, sketch)
    out = quotation_out(q)
    out.pdf_url = pdf
    if rev := revision_info(q):
        out.revision = QuoteRevisionOut(reason=rev["revision_reason"], previous_version=rev["previous_version"],
                                        previous_total=rev["previous_total"])
    if sketch is not None:
        images = view.sketch_image_urls(sketch)
        out.sketch = SketchForCustomer(id=sketch.id, version=sketch.version, preview_urls=images or previews,
                                       image_urls=images, approach_note=sketch.approach_note,
                                       estimated_writing_sec=sketch.estimated_writing_sec,
                                       similarity_score=sketch.similarity_score, **view.region_view(sketch, data["order"]),
                                       **view.tier_view(sketch), watermark_text=(sketch.watermark or {}).get("text"))
    out.note = QuotationCustomerOut.model_fields["note"].default
    out.ai_notice = QuotationCustomerOut.model_fields["ai_notice"].default
    return out


@router.put("/quotations/{quotation_id}/adjustment", dependencies=STAFF_ONLY, response_model=QuotationOut,
            summary="FR-31 Điều chỉnh tổng giá: trong ±15% ghi lý do; vượt thì chờ Manager duyệt (BR-09)")
def adjust(quotation_id: int, body: AdjustIn, svc: Quotes) -> QuotationOut:
    return quotation_out(svc.adjust(quotation_id, body.adjusted_total, body.reason))


@router.delete("/quotations/{quotation_id}/adjustment", dependencies=STAFF_ONLY, response_model=QuotationOut, summary="Bỏ điều chỉnh giá")
def clear_adjustment(quotation_id: int, svc: Quotes) -> QuotationOut:
    return quotation_out(svc.clear_adjustment(quotation_id))


@router.post("/quotations/{quotation_id}/send", dependencies=STAFF_ONLY, response_model=QuotationOut,
             summary="Gửi báo giá cho khách: tạo PDF, hiệu lực 7 ngày; đơn → AWAITING_PRIVACY (hoặc QUOTED nếu đã đồng ý chính sách)")
def send(quotation_id: int, svc: Quotes) -> QuotationOut:
    return quotation_out(svc.send(quotation_id))


@router.post("/quotations/{quotation_id}/cancel", dependencies=STAFF_ONLY, response_model=QuotationOut, summary="Hủy báo giá chưa gửi")
def cancel(quotation_id: int, svc: Quotes) -> QuotationOut:
    return quotation_out(svc.cancel(quotation_id))


@router.get("/quotations/{quotation_id}/pdf", response_model=FileLinkOut, summary="FR-32 Liên kết tải PDF báo giá")
def pdf(quotation_id: int, svc: Quotes) -> FileLinkOut:
    return FileLinkOut(url=svc.pdf_url(quotation_id))


# ---- money and schedule of an order (read-only for the workshop) ----------------------------------------
@router.get("/orders/{order_id}/payments", response_model=list[PaymentOut], summary="Các giao dịch thanh toán của đơn")
def order_payments(order_id: int, session: SessionDep, actor: WorkshopDep) -> list[PaymentOut]:
    from app.api.v1.payments import payment_out, refund_states
    order = WorkshopAccess(session, actor).order(order_id)
    rows = PaymentService(session).for_workshop(order.id)
    states = refund_states(rows)                       # money that is not on the order: still owed, being refunded, or returned
    out = []
    for p in rows:
        item = payment_out(p)
        item.refund_state = states.get(p.id)
        out.append(item)
    return out


@router.post("/orders/{order_id}/pickup/confirm", dependencies=STAFF_ONLY, response_model=OrderOut,
             summary="FR-23 Bàn giao tại xưởng: đối chiếu mã đơn + số điện thoại người nhận → đơn COMPLETED (chỉ Staff của đơn)",
             responses={409: {"model": ErrorOut, "description": "PICKUP_NOT_EXPECTED"},
                        422: {"model": ErrorOut, "description": "PICKUP_PHONE_MISMATCH"}})
def confirm_pickup(order_id: int, body: PickupConfirmIn, session: SessionDep, actor: WorkshopDep,
                   request: Request) -> OrderOut:
    return OrderOut.model_validate(PickupService(session, actor, client_ip(request)).confirm(order_id, body.phone))


@router.get("/orders/{order_id}/product-photos", response_model=list[WorkshopPhotoOut],
            summary="FR-49 Ảnh sản phẩm và kết quả QC của mọi job của đơn (chỉ đọc)")
def order_product_photos(order_id: int, session: SessionDep, actor: WorkshopDep, storage: StorageDep) -> list[WorkshopPhotoOut]:
    order = WorkshopAccess(session, actor).order(order_id)
    return [WorkshopPhotoOut(**p) for p in workshop_photos(session, order, storage)]


@router.get("/orders/{order_id}/jobs", response_model=list[JobOut], summary="Các job sản xuất đã xếp cho đơn")
def order_jobs(order_id: int, session: SessionDep, actor: WorkshopDep) -> list[JobOut]:
    order = WorkshopAccess(session, actor).order(order_id)
    return [JobOut.model_validate(j).model_copy(update={"order_code": order.code})
            for j in JobRepository(session).for_order(order.id)]


@router.get("/orders/{order_id}/certificate", responses={200: {"content": {"application/pdf": {}}},
                                                         409: {"model": ErrorOut, "description":
                                                               "CERTIFICATE_NOT_READY | CERTIFICATE_REVOKED"}},
            summary="U8 Thẻ chứng nhận (PDF khổ A6, có mã xác thực + QR tới trang xác thực công khai) để in kèm sản phẩm")
def certificate_card(order_id: int, session: SessionDep, actor: WorkshopDep) -> Response:
    order = WorkshopAccess(session, actor).order(order_id)
    data, name = CertificateService(session).card_pdf(order)
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/orders/{order_id}/studio", responses={404: {"model": ErrorOut, "description": "STUDIO_DRAFT_NOT_FOUND"}},
            summary="U5 Bản nháp studio đã tạo ra đơn: cờ cảnh báo (vd FORGERY_RISK), lịch sử sửa, hội thoại với trợ lý AI")
def order_studio(order_id: int, session: SessionDep, actor: WorkshopDep) -> dict:
    order = WorkshopAccess(session, actor).order(order_id)
    return studio_for_order(session, order.id)


@router.get("/orders/{order_id}/assistant",
            summary="V2 Trợ lý AI trên đơn: cờ cảnh báo (vd FORGERY_RISK) và hội thoại với khách (đơn không dùng trợ lý: rỗng)")
def order_assistant(order_id: int, session: SessionDep, actor: WorkshopDep) -> dict:
    order = WorkshopAccess(session, actor).order(order_id)
    return order_assistant_log(session, order.id)
