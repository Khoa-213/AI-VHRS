"""Sketch generation entry points used by the Staff sketch service (FR-14, UC-25).

OT-1 (copy / restore)  -> recovery.recover_page per original image
OT-3 (template)        -> text_to_stroke.compose_text (+ the customer's canvas drawing)
OT-2 (learned style)   -> the same composer with the writer's approved glyph set (style_source.StyleSource, Phase O3);
                          an OT-2 order without an approved style is not drawn automatically (Staff draw it by hand).
"""
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable

import logging

from app.core.errors import AppError
import unicodedata

from app.domain import text_layout
from app.models.order import OrderType
from app.services.stroke_ai import (outline_font, path_order, recovery, recovery_v2, reference, style_source, styled_text,
                                    text_to_stroke)
from app.services.stroke_ai import regions as regions_mod
from app.services.stroke_ai import ai_guide
from app.services.stroke_ai.trajectory import Metrics, Page, compute_metrics

logger = logging.getLogger(__name__)

ENGINE_VERSION = "1"
OT1_ENGINES = ("v1", "v2")             # Admin setting `ot1_recovery_engine` (OT-1 v2, R4); product default "v2" (owner, 2026-11-22)
# Similarity as a FLOOR of the K_cx suggestion, per similarity measure: below the first -> COMPLEX, below the second -> at
# least MEDIUM ("the original needs much correction", FR-29; v1 pixel IoU: assumption, U3). None = the similarity is NOT used:
# the v2 similarity (paths vs cleaned ink) is 96-99 % on every benchmark image and follows the true quality only weakly
# (r = 0.30, R4 report), so it cannot tell easy from hard pages (owner's decision 2026-11-22, option b).
SIMILARITY_THRESHOLDS: dict[str, tuple[float, float] | None] = {"ink-iou-v1": (70.0, 85.0), "ink-f1-v2": None}
MAX_AI_PAGES = 5                       # OT-1 images per generation run (keeps the request within NFR-01 limits)
EXPENSIVE_PENS = {"FOUNTAIN", "BRUSH"}  # SRS 3.2: fountain / brush pens are "complex" (FR-29)


def content_seed(text: str | None, canvas: dict | None, *, font_uri: str | None, font_size_mm: float, alignment: str,
                 paper_size: str, layout: dict[str, Any] | None) -> int:
    """The OT-3 variation seed derived from what is written, never from a row id. The studio preview and the Staff's
    official sketch of the same content therefore draw the same strokes (before, the studio used draft.id and the
    workshop order.id, so the two differed for no reason). Any change of content gives another seed, as it should."""
    key = {"text": unicodedata.normalize("NFC", text or ""), "canvas": canvas or None, "font_uri": font_uri,
           "font_size_mm": round(float(font_size_mm), 3), "alignment": alignment, "paper_size": paper_size,
           "layout": layout or None}
    raw = json.dumps(key, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return int(hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8], 16) & 0x7FFFFFFF


@dataclass
class Generated:
    pages: list[Page]
    engine: dict[str, Any]
    metrics: Metrics
    similarity: float | None
    complexity: str
    warnings: list[str] = field(default_factory=list)
    regions: list = field(default_factory=list)          # U4: regions.RegionDraft per word (OT-1 only)
    page_chars: list[int] = field(default_factory=list)  # OT-1 with `recount`: letters counted on each restored page


@dataclass(frozen=True)
class ImageSource:
    data: bytes
    rotation_deg: int = 0
    crop_box: dict[str, Any] | None = None
    guide: Any = None                  # ai_guide.Guide: what the AI said about this photo (with the customer's consent)
    ai_state: str = "NONE"             # `ai_guide.ai_state` of the photo: why there is, or is not, a guide


DEFAULT_K_LEVELS = {"SIMPLE": 1.0, "MEDIUM": 1.3, "COMPLEX": 1.6}   # FR-29; callers pass the active price list's values
_LEVELS = ("SIMPLE", "MEDIUM", "COMPLEX")


def judge_complexity(*, order_type: OrderType, pen_category: str | None, metrics: Metrics, chars: int,
                     has_canvas: bool, similarity: float | None, font_size_mm: float | None = None,
                     similarity_method: str = "ink-iou-v1",
                     k_levels: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """K_cx suggestion (FR-29) as a MEASURED ratio (owner, 2026-12-19; stroke_ai/reference.py):

        ratio = estimated writing time of one copy / (N x t_KTC)

    i.e. how many times longer the order takes than N standard characters, and the level is the one whose K is nearest to
    it. Letter size, font, diacritics and pen lifts are all inside the time, so there is no separate threshold for them
    (`font_size_mm` is kept for the callers; it no longer decides anything). The rules that are not about time stay as
    FLOORS: decoration (canvas) and fountain / brush pens are COMPLEX (FR-29's wording), with the v1 similarity an original
    that needs much correction is at least MEDIUM, and a learned style (OT-2) is at least MEDIUM as before (there is no
    template to compare it with). Without a character count the ratio cannot be formed: MEDIUM.
    The Staff confirm the level; the record says how it was reached."""
    k = {lv: float((k_levels or DEFAULT_K_LEVELS)[lv]) for lv in _LEVELS}
    t_ktc = reference.t_ktc_sec()
    record: dict[str, Any] = {"basis": "time-ratio", "writing_sec": metrics.estimated_writing_sec, "chars": chars,
                              "t_ktc_sec": t_ktc, "k_levels": k}
    if chars > 0 and metrics.estimated_writing_sec > 0:
        ratio = metrics.estimated_writing_sec / (chars * t_ktc)
        level = min(_LEVELS, key=lambda lv: (abs(k[lv] - ratio), _LEVELS.index(lv)))
        record["ratio"] = round(ratio, 2)
    else:
        level, record["basis"] = "MEDIUM", "no-character-count"
    record["by_ratio"] = level
    floor, reason = "SIMPLE", None
    limits = SIMILARITY_THRESHOLDS[similarity_method]
    if has_canvas:
        floor, reason = "COMPLEX", "canvas"
    elif pen_category in EXPENSIVE_PENS:
        floor, reason = "COMPLEX", "pen"
    elif limits is not None and similarity is not None and similarity < limits[1]:
        floor, reason = ("COMPLEX" if similarity < limits[0] else "MEDIUM"), "similarity"
    elif order_type == OrderType.OT2_LEARNED_STYLE:
        floor, reason = "MEDIUM", "learned-style"
    if _LEVELS.index(floor) > _LEVELS.index(level):
        level, record["floor"] = floor, reason
    return level, record


def suggest_complexity(**kwargs: Any) -> str:
    return judge_complexity(**kwargs)[0]


def generate_ot1(images: list[ImageSource], *, paper_size: str, v_max_mm_s: float, pen_category: str | None,
                 chars: int, recovery_engine: str = "v1", k_levels: dict[str, Any] | None = None,
                 recount: bool = False) -> Generated:
    """`recovery_engine` "v1" = recovery.py (unchanged); "v2" = recovery_v2.py (docs/OT1_RECOVERY_V2_PLAN.md): sheet found and
    straightened, ruling / creases / edge shadow removed, tolerant-F1 similarity, `noise_removed` per page in the engine
    record. Any other value is treated as "v1".
    `recount` (v2 only): the letters are counted on the restored strokes (`page_chars`, one per image) and the complexity is
    judged with that count instead of `chars`. A page that cannot be counted leaves `chars` and an empty `page_chars`."""
    if not images:
        raise AppError(422, "NO_ORIGINAL_IMAGE", "Đơn chưa có ảnh bản gốc để phục dựng.")
    if len(images) > MAX_AI_PAGES:
        raise AppError(422, "AI_TOO_MANY_PAGES",
                       f"Phục dựng tự động tối đa {MAX_AI_PAGES} ảnh mỗi lần; hãy tải phác thảo thủ công.")
    v2 = recovery_engine == "v2"
    pages, stats, regions, geos = [], [], [], []
    guided: list[dict[str, Any] | None] = []
    for page_no, src in enumerate(images, start=1):
        if v2:
            page, st, g, ai = _recover_guided(src, paper_size)
            geos.append(g)
            guided.append(ai)
        else:
            page, st = recovery.recover_page(src.data, paper_size=paper_size, rotation_deg=src.rotation_deg,
                                             crop_box=src.crop_box)
        pages.append(page)
        stats.append(st)
        for r in st.regions:
            r.page_no = page_no
            regions.append(r)
    similarity = round(sum(s.similarity for s in stats) / len(stats), 2)
    order_summary = _order_ot1(pages, regions)                                   # U7
    metrics = compute_metrics(pages, v_max_mm_s)
    warnings = sorted({w for s in stats for w in s.warnings})
    method = "ink-f1-v2" if v2 else "ink-iou-v1"
    engine = {"name": "ot1-recovery-v2" if v2 else "zhang-suen-skeleton", "version": "2" if v2 else ENGINE_VERSION,
              "similarity_method": method,
              "pages": [{"similarity": s.similarity, "mm_per_px": s.mm_per_px, "stroke_width_mm": s.stroke_width_mm,
                         "deskew_deg": s.deskew_deg} for s in stats]}
    for info, g in zip(engine["pages"], geos):            # v2 only: what was found / removed on each photo
        info.update({"paper": g["paper"], "placement": g["placement"], "noise_removed": g["noise_removed"],
                     "tone": g.get("tone")})                # 2026-12-09: coloured paper, ink told by the pen's colour
        # where the photo's frame lies on the sheet: enough to lay the same strokes on a sheet of another size without
        # recovering them again (`sketch_geometry.refit`, owner 2026-12-21)
        info["frame"] = {"size_px": [float(g["size"][0]), float(g["size"][1])],
                         "offset_mm": [float(g["offset_mm"][0]), float(g["offset_mm"][1])], "margin_mm": 10.0}
    for info, src, ai in zip(engine["pages"], images, guided):
        info["restored"] = ai_guide.restored(src.ai_state, ai)      # 2026-12-20: by the system alone, or with the AI
    for info, ai in zip(engine["pages"], guided):         # 2026-12-19: what the AI said, what was tried, what is missing
        if ai is not None:
            info["ai"] = ai
            if ai["words_missing"] and ai["tried"][ai["chosen"]]["coverage"] < ai_guide.GOOD:
                warnings.append("AI_WORDS_MISSING")
    for page, src, ai in zip(pages, images, guided):      # 2026-12-22: far more strokes than letters: the paper was traced
        if ai is not None and src.guide is not None and ai_guide.mostly_noise(len(page.strokes), src.guide.transcript):
            warnings.append("TOO_MANY_STROKES")
    warnings = sorted(set(warnings))
    page_chars: list[int] = []
    if recount and v2:
        from app.services import char_estimate              # here: it imports the recovery
        page_chars = [char_estimate.from_restored(p, g["mm_per_px"], g["size"]) for p, g in zip(pages, geos)]
        if all(page_chars):
            chars = sum(page_chars)
        else:
            page_chars = []
    complexity, engine["complexity"] = judge_complexity(
        order_type=OrderType.OT1_COPY_RESTORE, pen_category=pen_category, metrics=metrics, chars=chars, has_canvas=False,
        similarity=similarity, similarity_method=method, k_levels=k_levels)
    engine["complexity_basis"] = engine["complexity"]["basis"]    # v2: the similarity is not used (owner, 2026-11-22)
    if any(r.label != "ORIGINAL" for r in regions):
        warnings.append("UNCERTAIN_REGIONS")                 # U4: Staff should review the RESTORED regions
    engine["regions"] = {"method": "word-local-ink-f1-v2" if v2 else "word-local-ink-iou-v1",
                         "uncertain_below": regions_mod.UNCERTAIN_BELOW}
    engine["path_order"] = order_summary
    return Generated(pages, engine, metrics, similarity, complexity, warnings, regions, page_chars)


def _recover_guided(src: ImageSource, paper_size: str):
    """One photo through recovery v2. With a Guide (`ai_guide.py`): the recovery as measured first; when the AI's reading
    finds words without ink (or sitting badly on their ink), the settings its analysis suggests are tried and the result covering the reading best is kept.
    Returns (page, stats, geometry, the page's `ai` record or None)."""
    def run(options):
        return recovery_v2.recover_page(src.data, paper_size=paper_size, rotation_deg=src.rotation_deg,
                                        crop_box=src.crop_box, options=options,
                                        ink_hint=src.guide.ink if options is not None and options.ink == "ai" else None)
    best = run(None)
    guide = src.guide
    if guide is None:
        return (*best, None)
    try:
        return _guided(run, best, guide)
    except Exception:                                       # noqa: BLE001
        # the AI's answer is help, never a condition (owner 2026-12-20): whatever goes wrong with it (a broken
        # picture, an answer in a shape nobody foresaw, a fault in the guided steps), the system's own recovery stands
        logger.exception("OT-1 guided recovery failed; the system's own recovery is kept")
        return (*best, None)


def _guided(run, best, guide):
    cov = ai_guide.score(best[1].regions, guide.transcript, ai_guide.pieces(best[0]))
    tried = [(recovery_v2.DEFAULT, cov)]
    chosen = 0
    # why the AI's picture was not followed, kept on the order (owner 2026-12-21: on the server the picture was there and
    # the drawing was the system's own, with nothing saying why; the same photo and picture were followed on a laptop)
    unused: dict[str, Any] | None = None
    if cov is not None or guide.ink:
        for options in ai_guide.plan(guide, tone_used=best[2].get("tone") is not None):
            if cov is None and options.ink != "ai":         # nothing to score against: only the AI's picture is tried
                continue
            if cov is not None and tried[chosen][1].good and not ai_guide.always(options):
                continue
            try:
                res = run(options)
            except AppError as exc:
                tried.append((options, None))           # this setting finds nothing: not a result
                if options.ink == "ai":
                    unused = {"status": "REFUSED", "detail": exc.code}
                continue
            except Exception as exc:                    # noqa: BLE001  one setting that breaks is not a result either
                logger.exception("OT-1 guided recovery: the setting %s failed", options.summary())
                tried.append((options, None))
                if options.ink == "ai":
                    unused = {"status": "ERROR", "detail": f"{type(exc).__name__}: {exc}"[:300]}
                continue
            if options.ink == "ai" and (res[2].get("ink_map") or {}).get("status") != "USED":
                tried.append((options, None))           # the map was not usable: the same recovery as without it
                unused = {k: v for k, v in (res[2].get("ink_map") or {"status": "NO_RECORD"}).items()
                          if isinstance(v, (str, int, float, bool)) or v is None}
                continue
            c = ai_guide.score(res[1].regions, guide.transcript, ai_guide.pieces(res[0]))
            tried.append((options, c))
            if options.ink == "ai" and (res[2].get("ink_map") or {}).get("mode") == "follow":
                # the AI's picture is the master (owner 2026-12-19): strokes traced from it are the result, whatever
                # the score of the recovery's own reading; nothing else is tried after it
                best, chosen = res, len(tried) - 1
                break
            if ai_guide.better(c, tried[chosen][1], preferred=ai_guide.rank(options) > ai_guide.rank(tried[chosen][0])):
                best, chosen = res, len(tried) - 1
    rec = ai_guide.record(guide, tried, chosen)
    if guide.ink:
        rec["ink_map"] = best[2].get("ink_map") or {"status": "NOT_USED", **({"why": unused} if unused else {})}
    return (*best, rec)


def _order_ot1(pages: list[Page], regions: list) -> dict[str, Any]:
    """OT-1: a U4 region (one word) is one group; the order is kept (reading order), so the ranges stay as recovered."""
    by_page: dict[int, list] = {}
    for r in regions:
        by_page.setdefault(r.page_no, []).append(r)
    for page_no, page in enumerate(pages, start=1):
        for r in by_page.get(page_no, []):
            for s in page.strokes[r.stroke_start:r.stroke_end]:
                s.group = r.region_no
    results, summary = path_order.optimise_pages(pages)
    for page_no, res in enumerate(results, start=1):
        new_pos = {old: new for new, old in enumerate(res.order)}
        for r in by_page.get(page_no, []):
            n = r.stroke_end - r.stroke_start
            r.stroke_start = new_pos[r.stroke_start]
            r.stroke_end = r.stroke_start + n
    return summary


def generate_ot3(text: str | None, canvas: dict | None, *, font_uri: str | None, font_size_mm: float | None,
                 alignment: str | None, paper_size: str, seed: int | None, v_max_mm_s: float, pen_category: str | None,
                 chars: int, font_loader: Callable[[str], bytes | None] | None = None,
                 layout: dict[str, Any] | None = None, style: dict[str, Any] | None = None,
                 grid: text_layout.PaperGrid | None = None, k_levels: dict[str, Any] | None = None) -> Generated:
    """`style` (OT-2, Phase O3): {"id", "sha256", "glyph_set"} of the writer's approved style; it replaces the template font
    (`font_uri` is then ignored and the complexity is judged as OT-2).
    `layout` (domain/text_layout.py) carries sizes and styles of parts of the text and the placement on the page (margins,
    vertical alignment); without it the text is plain, 15 mm margins, from the top.
    `seed` None (the normal case) = `content_seed` of the content; an explicit seed is a deliberate variant (Staff).
    `grid` (2026-11-30): the printed sheet of the order's paper; the text keeps out of its decoration and, on a ruled
    sheet, stands on the printed lines. The customer's own drawing (`canvas`) is left where the customer put it."""
    size = float(font_size_mm) if font_size_mm else text_to_stroke.DEFAULT_FONT_SIZE_MM
    if style is not None:
        font_uri = f"style:{style['id']}:{style['sha256'][:16]}"     # the seed follows the exact glyph set
    seed_source = "explicit" if seed is not None else "content"
    if seed is None:
        seed = content_seed(text, canvas, font_uri=font_uri, font_size_mm=size, alignment=alignment or "LEFT",
                            paper_size=paper_size, layout=layout)
    pages: list[Page] = []
    plain_pages: list[Page] | None = None        # the same text without styles: the complexity (so the price) is judged on this
    styled = None
    placement = text_layout.TextLayout()
    if text and text.strip():
        if not font_uri:
            raise AppError(422, "TEMPLATE_REQUIRED", "Đơn chưa chọn mẫu chữ.")
        if layout:
            try:
                parsed = text_layout.parse(layout, unicodedata.normalize("NFC", text))
            except text_layout.TextLayoutError as exc:
                raise AppError(422, "INVALID_LAYOUT", exc.message, exc.details) from exc
            styled = None if parsed.is_plain else parsed
            placement = parsed
        outline = font_uri.startswith(outline_font.OUTLINE_PREFIX)
        fresh = None
        if style is not None:
            try:
                style_source.StyleSource(style["glyph_set"], seed)
            except style_source.StyleError as exc:
                raise AppError(409, "STYLE_UNAVAILABLE", "Bộ nét của đơn không đọc được; hãy chọn bộ nét khác.") from exc

            used: list = []

            def fresh():                                     # each composition takes the samples in the same order
                used.append(style_source.StyleSource(style["glyph_set"], seed))
                return used[-1]
            source, name = None, None
        elif outline:
            if font_loader is None:
                raise AppError(409, "FONT_FILE_MISSING", "Không đọc được file font của mẫu chữ từ kho lưu trữ.")
            source = outline_font.load_source(font_uri[len(outline_font.OUTLINE_PREFIX):], font_loader)
            name = None
        else:
            source, name = None, text_to_stroke.font_name_from_uri(font_uri)
        where = {"margins": placement.page_margins, "vertical_align": placement.page_vertical_align, "grid": grid}
        plain_pages = text_to_stroke.compose_text(text, font_name=name, source=fresh() if fresh else source,
                                                  paper_size=paper_size,
                                                  font_size_mm=size, alignment=alignment or "LEFT", seed=seed, **where)
        if styled:
            pages = styled_text.compose_styled(text, styled, font_name=name, source=fresh() if fresh else source,
                                               paper_size=paper_size,
                                               font_size_mm=size, alignment=alignment or "LEFT", seed=seed, **where)
        else:
            pages = plain_pages
    canvas_strokes = text_to_stroke.canvas_to_strokes(canvas or {}, paper_size)
    if canvas_strokes:
        if not pages:
            pages = [Page(paper_size)]
        pages[0].strokes.extend(canvas_strokes)
        if plain_pages is not None and plain_pages is not pages:
            plain_pages[0].strokes.extend(canvas_strokes)
    if not pages:
        raise AppError(422, "NO_CONTENT", "Đơn chưa có nội dung chữ hoặc hình vẽ để sinh phác thảo.")
    _, order_summary = path_order.optimise_pages(pages)                         # reading order kept (owner 2026-11-29)
    metrics = compute_metrics(pages, v_max_mm_s)
    kind = ("learned-style-compose" if style is not None
            else "outline-centerline-compose" if font_uri and font_uri.startswith(outline_font.OUTLINE_PREFIX)
            else "hershey-vi-compose")
    engine = {"name": kind if text else "canvas-passthrough", "version": ENGINE_VERSION,
              "font_uri": font_uri, "font_size_mm": size, "alignment": alignment or "LEFT", "seed": seed,
              "seed_source": seed_source}
    if style is not None:
        probe = style_source.StyleSource(style["glyph_set"], seed)
        joins = getattr(used[-1], "joined_pairs", 0) if used else 0
        engine.update({"font_uri": None, "style_id": style["id"], "glyph_set_sha256": style["sha256"],
                       "style_scale": probe.scale_source, "letters": "joined" if joins else "separate", "joined_pairs": joins})
    if text and text.strip():
        m = grid.margins(placement.page_margins) if grid else placement.page_margins
        engine["margins_mm"] = {"top": m.top, "bottom": m.bottom, "left": m.left, "right": m.right}
        if grid is not None:                                # what of the printed sheet the layout followed
            engine["paper_grid"] = grid.to_json()
        engine["vertical_align"] = placement.page_vertical_align
    engine["path_order"] = order_summary
    if styled:                                              # complexity (and so the price) deliberately ignores styles
        engine["layout"] = {"spans": len(styled.spans), "line_spacing": styled.line_spacing}
        if styled.paragraphs:                               # V2 Phase D
            engine["layout"]["paragraphs"] = len(styled.paragraphs)
    if kind == "outline-centerline-compose" and text:
        engine["stroke_order"] = "reconstructed"          # a person would not write the letters in this order
    judged = compute_metrics(plain_pages, v_max_mm_s) if plain_pages is not None and plain_pages is not pages else metrics
    complexity, engine["complexity"] = judge_complexity(
        order_type=OrderType.OT2_LEARNED_STYLE if style is not None else OrderType.OT3_TEMPLATE, pen_category=pen_category,
        metrics=judged, chars=chars, has_canvas=bool(canvas_strokes), similarity=None, font_size_mm=size, k_levels=k_levels)
    engine["complexity_basis"] = engine["complexity"]["basis"]
    return Generated(pages, engine, metrics, None, complexity)
