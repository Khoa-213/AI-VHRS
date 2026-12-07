"""Manager-only administration of materials, templates, handwriting styles, robots and prices.

FR-30 (PricingConfig with versions), FR-39 (robots), FR-41 (papers / pens / inks / compatibility / stock),
FR-42 (templates active/inactive, approve handwriting styles). Rows are switched off rather than deleted; only a row
nothing points at yet can be deleted (DELETE routes, 2026-12-05). Admin has no
access here (BR-02: Manager runs production, prices and materials; Admin only administers the system).
"""
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.services.scheduling import robot_owners
from app.api.deps import SessionDep, client_ip, require_roles
from app.api.ops_schemas import (ItemKind, MoveKind, ReceiptIn, ReceiptOut, StockItemOut, StockMovementOut, CompatIn, CompatOut, InkIn, InkOut, InkPatch, PaperIn, PaperOut, PaperPatch, PenIn,
                                 PenOut, PenPatch, ProfileIn, ProfileOut, ProfilePatch, ProfileVerifyIn, SpecsIn, PricingOut, PricingSaveIn, RobotIn, RobotOut, RobotPatch, StockIn,
                                 StyleOut, TemplateAdminOut, TemplateIn, TemplatePatch)
from app.api.schemas import ErrorOut, Page
from app.api.staff_schemas import ReasonIn
from app.api.v1.orders import optional_storage
from app.core.errors import AppError
from app.integrations.storage import ObjectStorage, optional_media_storage
from app.models.account import Account, RoleCode
from app.models.ops import RobotStatus
from app.models.order import StyleStatus
from app.repositories.catalog import CatalogRepository
from app.repositories.ops import RobotRepository
from app.domain import material_specs
from app.services import catalog_media
from app.services.manager_catalog import ManagerCatalogService
from app.services.stock import StockService
from app.services.material_profiles import MaterialProfileService

router = APIRouter(prefix="/manager", tags=["Manager"])
ManagerDep = Annotated[Account, Depends(require_roles(RoleCode.MANAGER.value))]


def _svc(session: SessionDep, manager: ManagerDep, request: Request) -> ManagerCatalogService:
    return ManagerCatalogService(session, manager, client_ip(request))


Svc = Annotated[ManagerCatalogService, Depends(_svc)]


def _profiles(session: SessionDep, manager: ManagerDep, request: Request) -> MaterialProfileService:
    return MaterialProfileService(session, manager, client_ip(request))


Profiles = Annotated[MaterialProfileService, Depends(_profiles)]
RobotStatusQuery = Annotated[RobotStatus | None, Query(alias="status")]


# ---- product photos (migration 0030) ---------------------------------------------------------------
async def image_body(request: Request, _: ManagerDep) -> bytes:
    """The request body is the image file itself. It is read only after the caller is known to be a Manager, and never
    past the size limit (a larger body is refused without being kept in memory)."""
    limit = catalog_media.MAX_BYTES
    too_large = AppError(422, "FILE_TOO_LARGE", f"Ảnh tối đa {limit // (1024 * 1024)} MB.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise too_large
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise too_large
        chunks.append(chunk)
    return b"".join(chunks)


ImageBody = Annotated[bytes, Depends(image_body)]
Media = Annotated[ObjectStorage | None, Depends(optional_media_storage)]
_IMAGE_BODY = {"requestBody": {"required": True, "content": {
    mime: {"schema": {"type": "string", "format": "binary"}} for mime in ("image/jpeg", "image/png", "image/webp")}}}
_IMAGE_NOTE = ("Thân request là chính file ảnh (không phải multipart, không phải JSON), `Content-Type: image/jpeg | image/png | "
               "image/webp`, tối đa 5 MB. BE đọc loại ảnh thật từ nội dung file, xoay ảnh JPEG cho đúng chiều, thu về cạnh dài "
               "tối đa 800 px, lưu WebP và bỏ EXIF (vị trí GPS, máy chụp). Ảnh cũ bị thay; `image_url` mới khác URL cũ. "
               "Lỗi: `422 FILE_TOO_LARGE | UNSUPPORTED_FILE | INVALID_IMAGE | IMAGE_TOO_MANY_PIXELS | IMAGE_TOO_SMALL`, "
               "`503 STORAGE_NOT_CONFIGURED | STORAGE_UNAVAILABLE | MEDIA_BUCKET_NOT_PUBLIC`.")
_IMAGE_GONE = "Gỡ ảnh: `image_url` thành null, file bị xoá khỏi kho (bản đã cache có thể còn tối đa 1 ngày). Gọi lại không lỗi."
_DELETE_NOTE = ("Chỉ xoá được khi chưa có gì trỏ tới: đơn (kể cả báo giá), phiếu nhập / xuất kho, hồ sơ đo, hiệu chuẩn, vị trí giấy đã đo, bản nháp studio đang mở; ngược lại `409 IN_USE {uses}` → hãy tắt (`is_active=false`). Ảnh của mục bị xoá khỏi kho sau khi commit. Ghi audit `CATALOG_*_DELETE` / `TEMPLATE_DELETE`.")


# ---- papers --------------------------------------------------------------------------------------
@router.get("/papers", response_model=list[PaperOut], summary="FR-41 Danh sách giấy (kể cả đã ngừng) + tồn kho")
def papers(session: SessionDep, _: ManagerDep) -> list[PaperOut]:
    return [PaperOut.model_validate(p) for p in CatalogRepository(session).all_papers()]


@router.post("/papers", response_model=PaperOut, status_code=status.HTTP_201_CREATED, summary="Thêm loại giấy")
def create_paper(body: PaperIn, svc: Svc) -> PaperOut:
    return PaperOut.model_validate(svc.create_paper(body.model_dump()))


@router.patch("/papers/{paper_id}", response_model=PaperOut, summary="Sửa thông tin / giá / bật-tắt loại giấy")
def update_paper(paper_id: int, body: PaperPatch, svc: Svc) -> PaperOut:
    return PaperOut.model_validate(svc.update_paper(paper_id, body.model_dump(exclude_unset=True)))


@router.put("/papers/{paper_id}/image", response_model=PaperOut, openapi_extra=_IMAGE_BODY,
            summary="Tải ảnh thật của loại giấy (thay ảnh cũ)", description=_IMAGE_NOTE)
def paper_image(paper_id: int, data: ImageBody, svc: Svc, media: Media) -> PaperOut:
    return PaperOut.model_validate(svc.set_image("paper", paper_id, data, media))


@router.put("/papers/{paper_id}/face", response_model=PaperOut, openapi_extra=_IMAGE_BODY,
            responses={422: {"model": ErrorOut, "description": "FACE_WRONG_SHAPE / UNSUPPORTED_FILE / FILE_TOO_LARGE / INVALID_IMAGE"}},
            summary="Tải ảnh mặt giấy: ảnh phẳng của một tờ, làm nền cho phác thảo",
            description=("Khác với ảnh sản phẩm (`/image`): đây là ảnh **cả một tờ giấy, đặt đứng, cắt sát bốn mép** (scan, hoặc "
                         "ảnh chụp đã nắn phẳng). BE vẽ phác thảo và ảnh xem trước trên chính ảnh này, nên hoạ tiết và dòng kẻ in "
                         "sẵn hiện đúng chỗ. Tỉ lệ ảnh phải khớp khổ giấy (lệch quá 6% → `422 FACE_WRONG_SHAPE`). Thân request là "
                         "file ảnh như `/image`; lưu WebP, cạnh dài tối đa 1600 px. Phác thảo đã sinh trước đó không tự đổi.\n\n"
                         "**Tự đọc ảnh** (`read=true`, mặc định): BE lấy **màu giấy** và dò **dòng kẻ in sẵn** từ chính ảnh này rồi "
                         "ghi vào `specs` (`tone_hex`, `line_pitch_mm`, `first_line_mm`, `margin_*_mm`) với `source = ASSUMED`, nên "
                         "giấy mới chỉ cần một lần tải ảnh là lên phác thảo và chữ đứng trên dòng kẻ. Giá trị do người nhập "
                         "(MEASURED / SUPPLIER, hoặc ASSUMED có ghi chú riêng) không bao giờ bị đè; giá trị đọc từ ảnh trước đó được "
                         "thay theo ảnh mới. Đây là ước lượng từ ảnh: hãy đo tờ giấy thật và sửa `specs` trước khi sản xuất."))
def paper_face(paper_id: int, data: ImageBody, svc: Svc, media: Media,
               read: Annotated[bool, Query(description="false: chỉ lưu ảnh, không đọc màu và dòng kẻ từ ảnh")] = True) -> PaperOut:
    return PaperOut.model_validate(svc.set_face(paper_id, data, media, read=read))


@router.delete("/papers/{paper_id}/face", response_model=PaperOut, summary="Gỡ ảnh mặt giấy",
               description="`face_url` thành null; phác thảo mới vẽ trên màu giấy (`specs.tone_hex`) hoặc nền gần trắng. Gọi lại không lỗi.")
def paper_face_remove(paper_id: int, svc: Svc, media: Media) -> PaperOut:
    return PaperOut.model_validate(svc.remove_face(paper_id, media))


@router.delete("/papers/{paper_id}/image", response_model=PaperOut, summary="Gỡ ảnh của loại giấy", description=_IMAGE_GONE)
def paper_image_remove(paper_id: int, svc: Svc, media: Media) -> PaperOut:
    return PaperOut.model_validate(svc.remove_image("paper", paper_id, media))


@router.delete("/papers/{paper_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Xoá loại giấy thêm nhầm (chưa dùng ở đâu)",
               description=_DELETE_NOTE, responses={409: {"model": ErrorOut, "description": "IN_USE"}})
def delete_paper(paper_id: int, svc: Svc, media: Media) -> Response:
    svc.delete_material("paper", paper_id, media)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/papers/{paper_id}/stock", response_model=PaperOut, summary="Điều chỉnh tồn kho giấy (ghi audit, có lý do)")
def paper_stock(paper_id: int, body: StockIn, svc: Svc) -> PaperOut:
    return PaperOut.model_validate(svc.adjust_stock("paper", paper_id, body.mode, body.quantity, body.reason))


# ---- pens & inks ---------------------------------------------------------------------------------
@router.get("/pens", response_model=list[PenOut], summary="FR-41 Danh sách bút (kể cả đã ngừng) + hồ sơ lực + tồn kho")
def pens(session: SessionDep, _: ManagerDep) -> list[PenOut]:
    return [PenOut.model_validate(p) for p in CatalogRepository(session).all_pens()]


@router.post("/pens", response_model=PenOut, status_code=status.HTTP_201_CREATED, summary="Thêm loại bút")
def create_pen(body: PenIn, svc: Svc) -> PenOut:
    return PenOut.model_validate(svc.create_pen(body.model_dump()))


@router.patch("/pens/{pen_id}", response_model=PenOut, summary="Sửa bút (hồ sơ lực, phụ phí, bật-tắt)")
def update_pen(pen_id: int, body: PenPatch, svc: Svc) -> PenOut:
    return PenOut.model_validate(svc.update_pen(pen_id, body.model_dump(exclude_unset=True)))


@router.post("/pens/{pen_id}/stock", response_model=PenOut, summary="Điều chỉnh tồn kho bút")
def pen_stock(pen_id: int, body: StockIn, svc: Svc) -> PenOut:
    return PenOut.model_validate(svc.adjust_stock("pen", pen_id, body.mode, body.quantity, body.reason))


@router.put("/pens/{pen_id}/image", response_model=PenOut, openapi_extra=_IMAGE_BODY,
            summary="Tải ảnh thật của bút / nét bút (thay ảnh cũ)", description=_IMAGE_NOTE)
def pen_image(pen_id: int, data: ImageBody, svc: Svc, media: Media) -> PenOut:
    return PenOut.model_validate(svc.set_image("pen", pen_id, data, media))


@router.delete("/pens/{pen_id}/image", response_model=PenOut, summary="Gỡ ảnh của bút", description=_IMAGE_GONE)
def pen_image_remove(pen_id: int, svc: Svc, media: Media) -> PenOut:
    return PenOut.model_validate(svc.remove_image("pen", pen_id, media))


@router.delete("/pens/{pen_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Xoá loại bút thêm nhầm (cùng các màu mực của nó, khi chưa dùng ở đâu)",
               description=_DELETE_NOTE, responses={409: {"model": ErrorOut, "description": "IN_USE"}})
def delete_pen(pen_id: int, svc: Svc, media: Media) -> Response:
    svc.delete_material("pen", pen_id, media)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/inks", response_model=list[InkOut], summary="Danh sách màu mực (lọc theo bút)")
def inks(session: SessionDep, _: ManagerDep, pen_id: int | None = Query(default=None)) -> list[InkOut]:
    return [InkOut.model_validate(i) for i in CatalogRepository(session).all_inks(pen_id)]


@router.post("/pens/{pen_id}/inks", response_model=InkOut, status_code=status.HTTP_201_CREATED,
             summary="Thêm màu mực cho một loại bút (BR-05)")
def create_ink(pen_id: int, body: InkIn, svc: Svc) -> InkOut:
    return InkOut.model_validate(svc.create_ink(pen_id, body.model_dump()))


@router.patch("/inks/{ink_id}", response_model=InkOut, summary="Sửa màu mực")
def update_ink(ink_id: int, body: InkPatch, svc: Svc) -> InkOut:
    return InkOut.model_validate(svc.update_ink(ink_id, body.model_dump(exclude_unset=True)))


@router.put("/inks/{ink_id}/image", response_model=InkOut, openapi_extra=_IMAGE_BODY,
            summary="Tải ảnh mẫu màu mực thật (thay ảnh cũ)", description=_IMAGE_NOTE)
def ink_image(ink_id: int, data: ImageBody, svc: Svc, media: Media) -> InkOut:
    return InkOut.model_validate(svc.set_image("ink", ink_id, data, media))


@router.delete("/inks/{ink_id}/image", response_model=InkOut, summary="Gỡ ảnh của màu mực", description=_IMAGE_GONE)
def ink_image_remove(ink_id: int, svc: Svc, media: Media) -> InkOut:
    return InkOut.model_validate(svc.remove_image("ink", ink_id, media))


@router.delete("/inks/{ink_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Xoá màu mực thêm nhầm (chưa dùng ở đâu)",
               description=_DELETE_NOTE, responses={409: {"model": ErrorOut, "description": "IN_USE"}})
def delete_ink(ink_id: int, svc: Svc, media: Media) -> Response:
    svc.delete_material("ink", ink_id, media)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/inks/{ink_id}/stock", response_model=InkOut, summary="Điều chỉnh tồn kho mực")
def ink_stock(ink_id: int, body: StockIn, svc: Svc) -> InkOut:
    return InkOut.model_validate(svc.adjust_stock("ink", ink_id, body.mode, body.quantity, body.reason))


# ---- U6: extended specs (each value with its source) and measured material profiles ---------------
@router.get("/material-specs/fields", summary="U6 Danh sách trường thông số mở rộng của giấy / bút / mực")
def spec_fields(_: ManagerDep) -> dict:
    return {"sources": list(material_specs.SOURCES), "fields": material_specs.catalog()}


@router.put("/papers/{paper_id}/specs", response_model=PaperOut, summary="U6 Ghi thông số mở rộng của giấy (thay toàn bộ)")
def paper_specs(paper_id: int, body: SpecsIn, svc: Svc) -> PaperOut:
    return PaperOut.model_validate(svc.set_specs("paper", paper_id, body.specs))


@router.put("/pens/{pen_id}/specs", response_model=PenOut, summary="U6 Ghi thông số mở rộng của bút (thay toàn bộ)")
def pen_specs(pen_id: int, body: SpecsIn, svc: Svc) -> PenOut:
    return PenOut.model_validate(svc.set_specs("pen", pen_id, body.specs))


@router.put("/inks/{ink_id}/specs", response_model=InkOut, summary="U6 Ghi thông số mở rộng của mực (thay toàn bộ)")
def ink_specs(ink_id: int, body: SpecsIn, svc: Svc) -> InkOut:
    return InkOut.model_validate(svc.set_specs("ink", ink_id, body.specs))


@router.get("/material-profiles", response_model=list[ProfileOut], summary="U6 Hồ sơ hiệu chuẩn giấy + bút + mực")
def material_profiles(svc: Profiles, paper_id: int | None = Query(default=None), pen_id: int | None = Query(default=None),
                      ink_id: int | None = Query(default=None)) -> list[ProfileOut]:
    return [ProfileOut.model_validate(p) for p in svc.list(paper_id, pen_id, ink_id)]


@router.post("/material-profiles", response_model=ProfileOut, status_code=status.HTTP_201_CREATED,
             summary="U6 Lập hồ sơ cho một tổ hợp (có line_width_mm = MEASURED, không có = UNCALIBRATED)")
def create_material_profile(body: ProfileIn, svc: Profiles) -> ProfileOut:
    return ProfileOut.model_validate(svc.create(body.model_dump()))


@router.patch("/material-profiles/{profile_id}", response_model=ProfileOut,
              summary="U6 Sửa hồ sơ (đổi số đo = lần đo mới, mất xác nhận)")
def update_material_profile(profile_id: int, body: ProfilePatch, svc: Profiles) -> ProfileOut:
    return ProfileOut.model_validate(svc.update(profile_id, body.model_dump(exclude_unset=True)))


@router.post("/material-profiles/{profile_id}/verify", response_model=ProfileOut,
             summary="U6 Xác nhận hồ sơ đã đo (MEASURED → VERIFIED)")
def verify_material_profile(profile_id: int, body: ProfileVerifyIn, svc: Profiles) -> ProfileOut:
    return ProfileOut.model_validate(svc.verify(profile_id, body.note))


# ---- compatibility -------------------------------------------------------------------------------
@router.get("/compatibility", response_model=list[CompatOut], summary="Ma trận tương thích giấy – bút (BR-05, BR-06)")
def compat(session: SessionDep, _: ManagerDep) -> list[CompatOut]:
    return [CompatOut.model_validate(c) for c in CatalogRepository(session).compat_rows()]


@router.put("/compatibility/{paper_id}/{pen_id}", response_model=CompatOut,
            summary="Đặt tương thích / không tương thích (thiếu dòng = không tương thích)")
def set_compat(paper_id: int, pen_id: int, body: CompatIn, svc: Svc) -> CompatOut:
    return CompatOut.model_validate(svc.set_compat(paper_id, pen_id, body.is_compatible, body.note))


# ---- templates & handwriting styles --------------------------------------------------------------
def _template_out(t) -> TemplateAdminOut:
    return TemplateAdminOut.model_validate(t).model_copy(update={"preview_url": t.preview_image_url})


@router.get("/templates", response_model=list[TemplateAdminOut], summary="FR-42 Mẫu chữ (kể cả đang tắt)")
def templates(session: SessionDep, _: ManagerDep) -> list[TemplateAdminOut]:
    return [_template_out(t) for t in CatalogRepository(session).all_templates()]


class FontOptionOut(BaseModel):
    font_uri: str
    source: Literal["hershey", "outline"] = Field(description="hershey: single-line font built in; outline: a font file in storage")
    name: str = Field(description="hershey: the font's short name (the FE words it); outline: the file name")
    kind: str = Field(description="the template kind that usually goes with it (a default, the Manager may change it)")
    used_by: int = Field(description="templates that use it now")


@router.get("/templates/fonts", response_model=list[FontOptionOut],
            summary="Font chọn được cho mẫu chữ mới (2026-11-30: chọn từ danh sách thay vì gõ font_uri)")
def template_fonts(session: SessionDep, _: ManagerDep) -> list[FontOptionOut]:
    """The built-in single-line (Hershey) fonts, then the outline font files already used by a template (stored under
    `fonts/`, checked when they were added). `font_uri` is what POST /templates takes."""
    from app.services.stroke_ai.outline_font import OUTLINE_PREFIX
    from app.services.stroke_ai.text_to_stroke import FONT_PREFIX, SUPPORTED_FONTS
    used: dict[str, int] = {}
    for t in CatalogRepository(session).all_templates():
        used[t.font_uri] = used.get(t.font_uri, 0) + 1
    out = [FontOptionOut(font_uri=f"{FONT_PREFIX}{n}", source="hershey", name=n, kind="SINGLE_LINE_FONT",
                         used_by=used.get(f"{FONT_PREFIX}{n}", 0)) for n in sorted(SUPPORTED_FONTS)]
    for uri in sorted(u for u in used if u.startswith(OUTLINE_PREFIX)):
        out.append(FontOptionOut(font_uri=uri, source="outline", name=uri.rsplit("/", 1)[-1], kind="TYPOGRAPHY", used_by=used[uri]))
    return out


@router.post("/templates", response_model=TemplateAdminOut, status_code=status.HTTP_201_CREATED,
             summary="Thêm mẫu chữ (font một nét `hershey:<tên>`)")
def create_template(body: TemplateIn, svc: Svc) -> TemplateAdminOut:
    return _template_out(svc.create_template(body.model_dump()))


@router.patch("/templates/{template_id}", response_model=TemplateAdminOut, summary="Sửa / bật-tắt mẫu chữ")
def update_template(template_id: int, body: TemplatePatch, svc: Svc) -> TemplateAdminOut:
    return _template_out(svc.update_template(template_id, body.model_dump(exclude_unset=True)))


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Xoá mẫu chữ thêm nhầm (chưa đơn nào dùng)",
               description=_DELETE_NOTE, responses={409: {"model": ErrorOut, "description": "IN_USE"}})
def delete_template(template_id: int, svc: Svc, media: Media) -> Response:
    svc.delete_template(template_id, media)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/styles", response_model=list[StyleOut], summary="FR-42 Bộ nét chờ duyệt (lọc theo trạng thái)")
def styles(svc: Svc, status_: StyleStatus | None = Query(default=StyleStatus.PENDING_REVIEW, alias="status")) -> list[StyleOut]:
    return [StyleOut.model_validate(s) for s in svc.styles(status_)]


@router.get("/styles/{style_id}", summary="OT-2 O2: bộ nét kèm từng ô của phiếu mẫu (trạng thái, nét đã dò, đã loại)")
def style_detail(style_id: int, svc: Svc) -> dict[str, Any]:
    return svc.style_detail(style_id)


@router.get("/styles/{style_id}/cells/{cell_id}.png", response_class=Response, summary="OT-2 O2: ảnh chụp một ô của phiếu")
def style_cell_image(style_id: int, cell_id: str, svc: Svc,
                     storage: Annotated[ObjectStorage | None, Depends(optional_storage)]) -> Response:
    return Response(svc.style_cell_image(style_id, cell_id, storage), media_type="image/png")


class StylePreviewIn(BaseModel):
    text: str | None = Field(default=None, max_length=200)


@router.post("/styles/{style_id}/preview", summary="Viết thử một câu bằng bộ nét trước khi duyệt")
def style_preview(style_id: int, body: StylePreviewIn, svc: Svc) -> dict[str, Any]:
    return svc.style_preview(style_id, body.text)


class SampleIn(BaseModel):
    rejected: bool


@router.put("/styles/{style_id}/samples/{sample_id}", summary="OT-2 O2: loại / lấy lại một mẫu trước khi duyệt",
            description="`sample_id` là mã ô (`p1c07`) hoặc dấu của ô chữ mang dấu (`p3c32:acute`).")
def style_sample(style_id: int, sample_id: str, body: SampleIn, svc: Svc) -> dict[str, Any]:
    return svc.set_sample(style_id, sample_id, body.rejected)


@router.post("/styles/{style_id}/approve", response_model=StyleOut, summary="Duyệt bộ nét (cần khách đã xác nhận quyền sử dụng)",
             description="OT-2 O2: bộ nét từ phiếu mẫu được ghi thành bộ glyph (`glyph_set_uri`, `coverage_pct`).")
def approve_style(style_id: int, svc: Svc,
                  storage: Annotated[ObjectStorage | None, Depends(optional_storage)]) -> StyleOut:
    return StyleOut.model_validate(svc.approve_style(style_id, storage))


@router.post("/styles/{style_id}/reject", response_model=StyleOut, summary="Từ chối bộ nét (kèm lý do)")
def reject_style(style_id: int, body: ReasonIn, svc: Svc) -> StyleOut:
    return StyleOut.model_validate(svc.reject_style(style_id, body.reason))


# ---- robots --------------------------------------------------------------------------------------
@router.get("/robots", response_model=list[RobotOut], summary="FR-39 Danh sách robot")
def robots(session: SessionDep, _: ManagerDep, status_: RobotStatusQuery = None) -> list[RobotOut]:
    owners = robot_owners(session)
    out = []
    for r in RobotRepository(session).list(status_):
        row = RobotOut.model_validate(r)
        row.technician_id, row.technician_name = owners.get(r.id, (None, None))
        out.append(row)
    return out


@router.post("/robots", response_model=RobotOut, status_code=status.HTTP_201_CREATED, summary="Thêm robot")
def create_robot(body: RobotIn, svc: Svc) -> RobotOut:
    return RobotOut.model_validate(svc.create_robot(body.model_dump()))


@router.patch("/robots/{robot_id}", response_model=RobotOut,
              summary="Sửa robot / đổi trạng thái (MAINTENANCE, BROKEN trả danh sách job cần xếp lại)")
def update_robot(robot_id: int, body: RobotPatch, svc: Svc) -> RobotOut:
    row, affected = svc.update_robot(robot_id, body.model_dump(exclude_unset=True))
    out = RobotOut.model_validate(row)
    out.technician_id, out.technician_name = robot_owners(svc.session).get(row.id, (None, None))
    out.affected_job_ids = affected
    return out


# ---- pricing (FR-30) -----------------------------------------------------------------------------
@router.get("/pricing-config", response_model=PricingOut, summary="Bảng giá đang áp dụng")
def pricing_current(svc: Svc) -> PricingOut:
    return PricingOut.model_validate(svc.pricing_current())


@router.get("/pricing-config/versions", response_model=list[PricingOut], summary="Mọi phiên bản bảng giá (mới nhất trước)")
def pricing_versions(svc: Svc) -> list[PricingOut]:
    return [PricingOut.model_validate(p) for p in svc.pricing_versions()]


@router.post("/pricing-config", response_model=PricingOut, status_code=status.HTTP_201_CREATED,
             summary="Lưu bảng giá mới = tạo phiên bản mới và áp dụng ngay (gồm ngưỡng điều chỉnh BR-09, cọc tối thiểu BR-10)",
             description="Chỉ cần gửi các trường muốn đổi; phần còn lại giữ như phiên bản hiện hành. Báo giá đã lập giữ "
                         "nguyên bảng giá của nó (BR-08).")
def save_pricing(body: PricingSaveIn, svc: Svc) -> PricingOut:
    changes = body.model_dump(exclude_unset=True, exclude={"note"})
    if "discount_tiers" in changes and changes["discount_tiers"] is not None:
        changes["discount_tiers"] = [{"min_qty": t["min_qty"], "pct": float(t["pct"]) if t["pct"] % 1 else int(t["pct"])}
                                     for t in changes["discount_tiers"]]
    return PricingOut.model_validate(svc.save_pricing({k: v for k, v in changes.items() if v is not None}, body.note))


# ---- stock in and out (migration 0033) ------------------------------------------------------------
def _stock(session: SessionDep, manager: ManagerDep, request: Request) -> StockService:
    return StockService(session, manager, client_ip(request))


StockSvc = Annotated[StockService, Depends(_stock)]


@router.get("/stock", response_model=list[StockItemOut],
            summary="Tồn kho mọi vật tư: tồn, mức tối thiểu, giấy giữ cho job đã lên lịch, trạng thái OK / LOW / SHORT")
def stock(svc: StockSvc) -> list[StockItemOut]:
    return [StockItemOut(**r) for r in svc.overview()]


@router.post("/stock/receipts", response_model=ReceiptOut, status_code=status.HTTP_201_CREATED,
             summary="Phiếu nhập kho nhiều dòng (cộng tồn kho, ghi sổ kho). Gửi lại cùng `client_ref` trả phiếu cũ (200)",
             responses={404: {"model": ErrorOut, "description": "ITEM_NOT_FOUND"},
                        422: {"model": ErrorOut, "description": "DUPLICATE_LINE"}})
def create_receipt(body: ReceiptIn, svc: StockSvc, response: Response) -> ReceiptOut:
    rec, created = svc.create_receipt(supplier=body.supplier or None, received_on=body.received_on, note=body.note or None,
                                      client_ref=body.client_ref, lines=[ln.model_dump() for ln in body.lines])
    if not created:
        response.status_code = status.HTTP_200_OK
    return ReceiptOut(**rec, created=created)


@router.get("/stock/receipts/{receipt_id}", response_model=ReceiptOut, summary="Một phiếu nhập kho và các dòng của nó")
def get_receipt(receipt_id: int, svc: StockSvc) -> ReceiptOut:
    return ReceiptOut(**svc.receipt(receipt_id))


@router.get("/stock/movements", response_model=Page[StockMovementOut],
            summary="Sổ kho: mọi lần nhập, xuất cho job, trả lại, kiểm kê (mới nhất trước)")
def movements(svc: StockSvc, kind: MoveKind | None = Query(default=None), item_kind: ItemKind | None = Query(default=None),
              item_id: int | None = Query(default=None), job_id: int | None = Query(default=None),
              page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> Page[StockMovementOut]:
    rows, total = svc.movements(kind=kind, item_kind=item_kind, item_id=item_id, job_id=job_id, page=page,
                                page_size=page_size)
    return Page(items=[StockMovementOut(**r) for r in rows], total=total, page=page, page_size=page_size)
