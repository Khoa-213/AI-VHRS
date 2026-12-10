"""FR-04, FR-09 (UC-06, UC-11): read-only catalog. Lists are already filtered by compatibility (BR-05)."""
import unicodedata
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import SessionDep, require_roles
from app.api.order_schemas import (InkOut, PaperOut, PenOut, PenWithInksOut, StyleOut, SuggestMaterialsOut,
                                   TemplateOut)
from app.api.schemas import ErrorOut
from app.core.ratelimit import rate_limit
from app.domain import text_layout
from app.models.account import Account, RoleCode
from app.models.order import HandwritingStyle, StyleStatus
from app.core.errors import AppError
from app.repositories.catalog import CatalogRepository
from app.api.v1.orders import optional_storage
from app.services import paper_look
from app.services.stroke_ai import outline_font, render_image, styled_text, text_to_stroke
from app.services.stroke_ai.trajectory import render_card, render_preview

router = APIRouter(prefix="/catalog", tags=["Catalog"])


@router.get("/papers", response_model=list[PaperOut], summary="Loại giấy và khổ đang bán (tối đa A4)")
def papers(session: SessionDep) -> list[PaperOut]:
    return [PaperOut.model_validate(p) for p in CatalogRepository(session).papers()]


@router.get("/pens", response_model=list[PenOut], summary="Bút, lọc theo giấy đã chọn (BR-05, BR-06)")
def pens(session: SessionDep, paper_id: int | None = Query(default=None)) -> list[PenOut]:
    repo = CatalogRepository(session)
    rows = repo.pens_for_paper(paper_id) if paper_id is not None else repo.pens()
    return [PenOut.model_validate(p) for p in rows]


@router.get("/suggest-materials", response_model=SuggestMaterialsOut,
            summary="Gợi ý vật tư theo giấy đã chọn: các bút tương thích kèm màu mực (BR-05, BR-06)",
            responses={404: {"description": "PAPER_NOT_FOUND"}})
def suggest_materials(session: SessionDep, paper_type_id: int = Query(ge=1)) -> SuggestMaterialsOut:
    repo = CatalogRepository(session)
    paper = repo.paper(paper_type_id)
    if paper is None or not paper.is_active:
        raise AppError(404, "PAPER_NOT_FOUND", "Không tìm thấy loại giấy.")
    pens = []
    for pen in repo.pens_for_paper(paper.id):
        inks = repo.inks_for_pen(pen.id)
        if inks:                                           # a pen without any active ink cannot be ordered
            pens.append(PenWithInksOut(**PenOut.model_validate(pen).model_dump(),
                                       inks=[InkOut.model_validate(i) for i in inks]))
    return SuggestMaterialsOut(paper=PaperOut.model_validate(paper), pens=pens)


@router.get("/pens/{pen_id}/inks", response_model=list[InkOut], summary="Màu mực của bút (BR-05)")
def inks(pen_id: int, session: SessionDep) -> list[InkOut]:
    return [InkOut.model_validate(i) for i in CatalogRepository(session).inks_for_pen(pen_id)]


@router.get("/templates", response_model=list[TemplateOut], summary="Thư viện mẫu chữ đang bật")
def templates(session: SessionDep) -> list[TemplateOut]:
    return [TemplateOut.model_validate(t).model_copy(update={"preview_url": t.preview_image_url})
            for t in CatalogRepository(session).templates()]


PREVIEW_CACHE = "public, max-age=3600"        # the same template and words draw the same picture
PAGE_COUNT_HEADER = "X-Page-Count"            # sheets the previewed text takes; exposed to browsers in `app.main` (CORS)


def _template_preview(tpl, text: str, *, size: float = 9.0, alignment: str = text_layout.DEFAULT_ALIGNMENT,
                      layout: dict | None = None, paper_size: str = "A5", fit: str = "page",
                      cache: str | None = None, materials: tuple | None = None, page: int = 1) -> Response:
    """PNG of one page of `text` in a template (the first unless `page` says otherwise), optionally with sizes and styles of parts of it and its placement
    (centred on the sheet unless chosen otherwise, as an order's text). A faint frame shows the margins. `fit="text"`:
    only the strokes, cut to the text (for the small picture of a style). Drawn from the same strokes as an order's
    sketch and with no stroke-start dots: the customer sees only what the robot writes (owner 2026-11-27).
    `materials` (paper, pen, ink rows; any may be None), 2026-11-30: the page is drawn on that paper with that pen and ink,
    laid out on the paper's printed sheet (its size, decoration and ruling) exactly as an order's sketch would be, and the
    margin frame is left out (the picture then shows only the sheet and the ink).
    `page` (2026-12-10): a long text flows onto further sheets and the picture used to show only the first, so the customer
    never saw the rest. The answer says how many sheets there are (`X-Page-Count`); a page past the last draws the last
    (the text got shorter while a later page was on screen)."""
    try:
        placement = text_layout.parse(layout or {}, unicodedata.normalize("NFC", text)).with_defaults()
    except text_layout.TextLayoutError as exc:
        raise AppError(422, "INVALID_LAYOUT", exc.message, exc.details) from exc
    parsed = None if placement.is_plain else placement
    paper, pen, ink = materials or (None, None, None)
    if paper is not None:
        paper_size = paper.sheet
    where = {"margins": placement.page_margins, "vertical_align": placement.page_vertical_align,
             "grid": paper_look.grid_of(paper)}
    if tpl.font_uri.startswith(outline_font.OUTLINE_PREFIX):
        # No shorter limit for outline fonts any more (2026-11-27): measured, 1,000 characters compose and draw in about
        # 15 ms; the only slow part is the first load of a font from storage (about 1 s), whatever the length.
        store = optional_storage()
        if store is None:
            raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
        source, name = outline_font.load_source(tpl.font_uri[len(outline_font.OUTLINE_PREFIX):], store.read), None
    else:
        source, name = None, text_to_stroke.font_name_from_uri(tpl.font_uri)
    if parsed:
        pages = styled_text.compose_styled(text, parsed, font_name=name, source=source, paper_size=paper_size,
                                           font_size_mm=size, alignment=alignment, **where)
    else:
        pages = text_to_stroke.compose_text(text, font_name=name, source=source, paper_size=paper_size, font_size_mm=size,
                                            alignment=alignment, **where)
    sheet = pages[min(max(page, 1), len(pages)) - 1]
    if materials is not None and fit != "text":
        png = render_image.render_png(sheet, **paper_look.render_args(paper, pen, ink))
    else:
        png = (render_card(sheet) if fit == "text" else
               render_preview(sheet, px_per_mm=4.0, margins=placement.page_margins, starts=False))
    headers = {PAGE_COUNT_HEADER: str(len(pages))}
    if cache:
        headers["Cache-Control"] = cache
    return Response(png, media_type="image/png", headers=headers)


def _active_template(session, template_id: int):
    tpl = CatalogRepository(session).template(template_id)
    if tpl is None or not tpl.is_active:
        raise AppError(404, "TEMPLATE_NOT_FOUND", "Không tìm thấy mẫu chữ.")
    return tpl


@router.get("/templates/{template_id}/preview", response_class=Response,
            responses={200: {"content": {"image/png": {}}}},
            # SR-08 (audit 2026-11-27): a public endpoint that renders an image had no limit at all (the POST below had one).
            # Generous on purpose: a catalogue page shows one image per template and a workshop shares one address.
            dependencies=[Depends(rate_limit("template_preview_get", 600, 60))],
            summary="FR-04 Xem thử mẫu chữ với nội dung tự gõ (ảnh PNG, không cần đăng nhập)")
def template_preview(template_id: int, session: SessionDep,
                     text: Annotated[str, Query(min_length=1, max_length=200)] = "Nét Việt",
                     fit: Annotated[Literal["page", "text"], Query(
                         description="page: cả tờ A5; text: chỉ nét chữ, cắt sát chữ (ảnh nhỏ cho thẻ mẫu chữ)")] = "page",
                     ) -> Response:
    return _template_preview(_active_template(session, template_id), text, fit=fit, cache=PREVIEW_CACHE)


class PreviewIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000, description="nội dung cần vẽ (trang `page`)")
    page: int = Field(default=1, ge=1, le=200, description=(
        "2026-12-10: trang cần vẽ (1 = trang đầu). Số trang của nội dung nằm ở header `X-Page-Count` của câu trả lời; "
        "`page` lớn hơn số trang thì vẽ trang cuối."))
    font_size_mm: float = Field(default=9.0, ge=text_layout.MIN_FONT_SIZE_MM, le=text_layout.MAX_FONT_SIZE_MM)
    alignment: Literal["LEFT", "CENTER", "RIGHT", "JUSTIFY"] = text_layout.DEFAULT_ALIGNMENT
    paper_size: Literal["A4", "A5", "A6"] = Field(default="A5", description="khổ giấy của tờ được vẽ (khổ của loại giấy đã chọn)")
    layout: dict[str, Any] | None = Field(default=None, description=(
        "Như `layout` của `PUT /orders/{id}/inputs/text` (kể cả `margins_mm`, `vertical_align`; mặc định căn giữa tờ giấy)."))
    paper_type_id: int | None = Field(default=None, description=(
        "2026-11-30: vẽ trên chính loại giấy này (ảnh mặt giấy hoặc màu giấy), dùng khổ của nó (bỏ qua `paper_size`), nới lề "
        "theo hoạ tiết và đặt chữ lên dòng kẻ in sẵn như phác thảo của đơn. Khi có trường này ảnh không còn khung lề mờ."))
    pen_type_id: int | None = Field(default=None, description="vẽ bằng nét của loại bút này (độ rộng, kiểu nét)")
    ink_color_id: int | None = Field(default=None, description="vẽ bằng màu mực này")


@router.post("/templates/{template_id}/preview", response_class=Response,
             dependencies=[Depends(rate_limit("template_preview", 60, 60))],
             responses={200: {"content": {"image/png": {}}}, 422: {"model": ErrorOut, "description": "INVALID_LAYOUT / UNSUPPORTED_CHARS / FONT_TOO_LARGE"}},
             summary="FR-08 Xem thử mẫu chữ với cỡ chữ, căn lề và kiểu chữ theo đoạn (ảnh PNG, không cần đăng nhập)",
             description="Một trang của nội dung (`page`, mặc định trang đầu) trên khổ `paper_size` (mặc định A5); header "
                         "`X-Page-Count` cho biết nội dung chiếm bao nhiêu trang. Dùng để khách xem trước vị trí chữ trên tờ "
                         "giấy (lề, trên / giữa / dưới, căn ngang), nghiêng / gạch chân / cỡ chữ trước khi lưu đơn. Ảnh vẽ từ chính "
                         "các nét robot sẽ viết, không có chấm đầu nét; khung mờ chỉ vùng trong lề, không phải nét viết.")
def template_preview_styled(template_id: int, body: PreviewIn, session: SessionDep) -> Response:
    materials = None
    if body.paper_type_id or body.pen_type_id or body.ink_color_id:
        repo = CatalogRepository(session)
        paper = repo.paper(body.paper_type_id) if body.paper_type_id else None
        pen = repo.pen(body.pen_type_id) if body.pen_type_id else None
        ink = repo.ink(body.ink_color_id) if body.ink_color_id else None
        for row, given, what in ((paper, body.paper_type_id, "loại giấy"), (pen, body.pen_type_id, "loại bút"),
                                 (ink, body.ink_color_id, "màu mực")):
            if given and (row is None or not row.is_active):
                raise AppError(404, "MATERIAL_NOT_FOUND", f"Không tìm thấy {what} đã chọn.")
        materials = (paper, pen, ink)
    return _template_preview(_active_template(session, template_id), body.text, size=body.font_size_mm,
                             alignment=body.alignment, layout=body.layout, paper_size=body.paper_size, materials=materials,
                             page=body.page)


@router.get("/text-styles", summary="FR-08 Cỡ chữ và kiểu chữ được phép (để dựng thanh công cụ soạn chữ)",
            description="Giới hạn cỡ chữ, giãn dòng, các kiểu (nghiêng, gạch chân đơn/đôi, gạch ngang), số đoạn tối đa. Không có chữ đậm. "
                        "Kiểu chữ không làm đổi giá.")
def text_styles() -> dict:
    return text_layout.capabilities()


@router.get("/my-styles", response_model=list[StyleOut], summary="UC-09 Bộ nét đã lưu (đã duyệt) của tôi")
def my_styles(session: SessionDep, customer: Annotated[Account, Depends(require_roles(RoleCode.CUSTOMER.value))]
              ) -> list[StyleOut]:
    rows = session.scalars(select(HandwritingStyle).where(
        HandwritingStyle.owner_id == customer.id, HandwritingStyle.status == StyleStatus.APPROVED)
        .order_by(HandwritingStyle.name))
    return [StyleOut.model_validate(r) for r in rows]
