"""OT-2 Phase O2 (owner approved 2026-11-20): the customer's handwriting styles built from the fixed sample sheet.

Flow: POST /styles -> either GET /styles/sheet.pdf (print, write by hand) and for each page POST .../upload-url, PUT the
photo to `upload_url`, POST .../confirm (the page is read on the server), or (2026-12-05) GET /styles/sheet-layout and for
each page PUT .../drawn with the strokes written on the screen (iPad + Apple Pencil, any pointer) -> GET /styles/{id}
(coverage, boxes with problems) -> POST /styles/{id}/submit (Manager review, `/manager/styles`). An approved style is
listed by `/catalog/my-styles`. The two ways mix: a page may be photographed and another drawn.
"""
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import SessionDep, client_ip, require_roles
from app.api.v1.orders import optional_storage
from app.integrations.storage import ObjectStorage
from app.models.account import Account, RoleCode
from app.models.order import StyleStatus
from app.services import handwriting_styles as svc_mod
from app.services.handwriting_styles import StyleService
from app.services.stroke_ai import sample_sheet

router = APIRouter(prefix="/styles", tags=["Handwriting styles (OT-2)"])
CustomerDep = Annotated[Account, Depends(require_roles(RoleCode.CUSTOMER.value))]


def _svc(session: SessionDep, customer: CustomerDep, request: Request,
         storage: Annotated[ObjectStorage | None, Depends(optional_storage)]) -> StyleService:
    return StyleService(session, customer, storage, client_ip(request))


Svc = Annotated[StyleService, Depends(_svc)]


class StyleCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    right_to_use_confirmed: bool
    keep_consent: bool = False


class PageSummary(BaseModel):
    page_no: int
    uploaded_at: datetime
    cells: dict[str, int]


class StyleDetailOut(BaseModel):
    id: int
    name: str
    status: StyleStatus
    sheet_version: str | None
    right_to_use_confirmed: bool
    keep_consent: bool
    coverage_pct: float
    missing: list[str]
    issues: list[dict[str, Any]]
    review_note: str | None
    rejected_samples: list[str] = []            # boxes ("p1c07") or marks ("p3c32:acute") the Manager dropped
    suspects: list[dict[str, Any]] = Field(default_factory=list, description=(
        "2026-12-05: boxes that look written for the character printed next to them (the writer slipped a box): "
        "{cell, page_no, char, like, confirmed}. `confirmed`: the customer said the box is written right "
        "(POST .../cells/{cell}/confirm). A warning; the server does not block submit (the web asks to write the box again)."))
    submitted_at: datetime | None
    approved_at: datetime | None
    created_at: datetime
    pages_total: int
    pages: list[PageSummary]


class PageUploadIn(BaseModel):
    mime_type: Literal["image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0)


class PageUploadOut(BaseModel):
    upload_id: str
    upload_url: str
    method: str
    expires_in: int


class PageConfirmIn(BaseModel):
    upload_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    mime_type: Literal["image/jpeg", "image/png"]


class PageOut(BaseModel):
    page_no: int
    cells: list[dict[str, Any]]          # {cell, char, status}; strokes are not sent back to the customer here


class DrawnCellIn(BaseModel):
    cell: str = Field(pattern=r"^p\d+c\d{2}$")
    strokes: list[list[list[float]]] = Field(default_factory=list, description=(
        "Each stroke its points [x, y] in mm from the box's top-left (a third value, e.g. pressure, is ignored); the box "
        "is `box_mm` square, the baseline `baseline_mm` under its top (GET /styles/sheet-layout)."))
    traced: bool = Field(default=False, description=(
        "2026-12-05: the box was read from a photo of this page and not written again on the screen (the FE sends the read "
        "boxes along when one box of a photographed page is written again): its strokes are not in the writer's order."))


class DrawnPageIn(BaseModel):
    cells: list[DrawnCellIn] = Field(max_length=80)
    pen_width_mm: float = Field(default=0.5, gt=0.1, le=2.0)


class DrawnPageOut(BaseModel):
    page_no: int
    pen_width_mm: float
    cells: list[dict[str, Any]]          # {cell, strokes} as sent, to go on with the page


def _detail(svc: StyleService, row) -> StyleDetailOut:
    return StyleDetailOut(**svc_mod.describe(svc.s, row))


@router.get("/sheet.pdf", summary="Phiếu mẫu chữ (PDF A4, in ra để viết tay)", response_class=Response)
def sheet_pdf(_: CustomerDep) -> Response:
    return Response(sample_sheet.sheet_pdf(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="phieu-mau-chu-{sample_sheet.SHEET_VERSION}.pdf"'})


@router.get("/sheet-layout", summary="Các ô của phiếu mẫu để vẽ trên màn hình (mm): trang, ô, chữ, chân chữ, chiều cao chữ")
def sheet_layout(_: CustomerDep) -> dict[str, Any]:
    return sample_sheet.layout_out()


@router.post("", response_model=StyleDetailOut, status_code=status.HTTP_201_CREATED, summary="Tạo bộ nét (DRAFT)")
def create_style(body: StyleCreateIn, svc: Svc) -> StyleDetailOut:
    return _detail(svc, svc.create(body.name, body.right_to_use_confirmed, body.keep_consent))


@router.get("", response_model=list[StyleDetailOut], summary="Bộ nét của tôi (mọi trạng thái trừ đã xoá)")
def my_styles(svc: Svc) -> list[StyleDetailOut]:
    return [_detail(svc, r) for r in svc.mine()]


@router.get("/{style_id}", response_model=StyleDetailOut, summary="Chi tiết bộ nét: độ phủ, chữ còn thiếu, ô có vấn đề")
def get_style(style_id: int, svc: Svc) -> StyleDetailOut:
    return _detail(svc, svc.get(style_id))


@router.get("/{style_id}/cells", summary="Nét đã đọc của từng ô (ảnh chụp hoặc vẽ trên màn hình), để khách xem bộ chữ của mình")
def style_cells(style_id: int, svc: Svc) -> list[dict[str, Any]]:
    """2026-12-05: every box of the pages done so far, as the server read it: {cell, page_no, char, status, strokes,
    rejected}. `strokes` are in x-height units from the box's printed baseline (y down), as the glyph set keeps them: in mm
    of the box, x * x_height_mm and y * x_height_mm + baseline_mm (GET /styles/sheet-layout). A photographed page has no
    strokes of its own to send back otherwise, so without this the customer's boxes stayed empty."""
    d = svc_mod.describe(svc.s, svc.get(style_id), with_strokes=True)
    return [{"cell": c["cell"], "page_no": c["page_no"], "char": c["char"], "status": c["status"], "strokes": c["strokes"],
             "rejected": c["rejected"], "like": c["like"]} for c in d["cells"]]


class PreviewIn(BaseModel):
    text: str | None = Field(default=None, max_length=200)


@router.post("/{style_id}/preview", summary="Viết thử một câu bằng bộ nét (các ô đã đọc, trừ mẫu bị loại)")
def style_preview(style_id: int, body: PreviewIn, svc: Svc) -> dict[str, Any]:
    """2026-12-05: {text, missing, width_mm, height_mm, strokes: [[[x, y], ...], ...]} in mm of the written block. Characters
    the style cannot write yet are left out and listed in `missing`."""
    return svc_mod.preview(svc.s, svc.get(style_id), body.text)


@router.post("/{style_id}/pages/{page_no}/upload-url", response_model=PageUploadOut, status_code=status.HTTP_201_CREATED,
             summary="Xin URL tải ảnh một trang phiếu", description="PUT ảnh thẳng lên `upload_url`, rồi gọi `confirm`.")
def page_upload_url(style_id: int, page_no: int, body: PageUploadIn, svc: Svc) -> PageUploadOut:
    upload_id, target = svc.request_upload(style_id, page_no, body.mime_type, body.size_bytes)
    return PageUploadOut(upload_id=upload_id, upload_url=target.url, method=target.method, expires_in=target.expires_in)


@router.post("/{style_id}/pages/{page_no}/confirm", response_model=PageOut,
             summary="Xác nhận ảnh trang phiếu: hệ thống đọc từng ô (không gửi ảnh ra ngoài)")
def page_confirm(style_id: int, page_no: int, body: PageConfirmIn, svc: Svc) -> PageOut:
    page = svc.confirm_upload(style_id, page_no, body.upload_id, body.mime_type)
    return PageOut(page_no=page.page_no, cells=[{"cell": c["cell"], "char": c["char"], "status": c["status"]}
                                                for c in page.read_result["cells"]])


@router.put("/{style_id}/pages/{page_no}/drawn", response_model=PageOut,
            summary="Lưu một trang viết trên màn hình (iPad + Apple Pencil, chuột): nét từng ô theo mm của ô; gửi lại thì thay trang",
            responses={422: {"description": "INVALID_STROKES / CELL_NOT_FOUND / SHEET_PAGE_INVALID"}, 409: {"description": "STYLE_NOT_DRAFT"}})
def page_drawn(style_id: int, page_no: int, body: DrawnPageIn, svc: Svc) -> PageOut:
    page = svc.save_drawn(style_id, page_no, [c.model_dump() for c in body.cells], body.pen_width_mm)
    return PageOut(page_no=page.page_no, cells=[{"cell": c["cell"], "char": c["char"], "status": c["status"]}
                                                for c in page.read_result["cells"]])


@router.get("/{style_id}/pages/{page_no}/drawn", response_model=DrawnPageOut | None,
            summary="Nét đã vẽ của một trang, để vẽ tiếp; null: trang chụp ảnh hoặc chưa làm")
def page_drawn_get(style_id: int, page_no: int, svc: Svc) -> DrawnPageOut | None:
    d = svc.drawn_cells(style_id, page_no)
    return DrawnPageOut(page_no=page_no, pen_width_mm=d.get("pen_width_mm") or 0.5, cells=d.get("cells") or []) if d else None


@router.post("/{style_id}/cells/{cell_id}/confirm", response_model=StyleDetailOut,
             summary="Khách xác nhận ô bị cảnh báo viết nhầm chữ là viết đúng (Manager vẫn thấy cảnh báo, kèm xác nhận)",
             responses={422: {"description": "CELL_NOT_FLAGGED"}, 409: {"description": "STYLE_NOT_DRAFT"}})
def confirm_slip(style_id: int, cell_id: str, svc: Svc) -> StyleDetailOut:
    return _detail(svc, svc.confirm_slip(style_id, cell_id))


@router.post("/{style_id}/submit", response_model=StyleDetailOut, summary="Gửi bộ nét cho xưởng duyệt")
def submit_style(style_id: int, svc: Svc) -> StyleDetailOut:
    return _detail(svc, svc.submit(style_id))


@router.post("/{style_id}/revise", response_model=StyleDetailOut, status_code=status.HTTP_201_CREATED,
             summary="Sửa lại bộ nét: bị từ chối thì mở lại; đã duyệt thì tạo bản sửa chép các trang")
def revise_style(style_id: int, svc: Svc) -> StyleDetailOut:
    return _detail(svc, svc.revise(style_id))


@router.delete("/{style_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Xoá bộ nét và ảnh phiếu")
def delete_style(style_id: int, svc: Svc) -> Response:
    svc.delete(style_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
