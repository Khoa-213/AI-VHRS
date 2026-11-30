"""Work out what each catalogue paper looks like from the photos at hand, and (with --apply) store it (owner 2026-11-30).

    python scripts/prepare_paper_looks.py --dir ../material/paper --out /tmp/looks            # dry run: report + pictures
    python scripts/prepare_paper_looks.py --dir ../material/paper --out /tmp/looks --apply    # write to the database / bucket

What it produces per paper (services/paper_look.py reads it when a sketch is drawn):
  * solid colour sheets: `specs.tone_hex`, the colour of the sheet in the photo (the seller's mark and anything lying on
    the sheet are left out);
  * printed letter sheets: `face_path`, a flat upright picture of one whole sheet (a flat design picture as it is; a product
    photo of a stack straightened to the sheet), and the ruling found on it: `specs.line_pitch_mm`, `first_line_mm`,
    `margin_*_mm` (where the printed lines run).

EVERY value written here has source ASSUMED and a note saying where it came from: these are sellers' photos, not
measurements of the real sheets. A stack photo is straightened to the outline of the whole stack, so its scale can be a
few percent off, and with it the place of the lines. Before production on a ruled sheet the workshop has to measure the
real sheet (line pitch, first line) and replace the picture with a scan (PUT /manager/papers/{id}/face).

Nothing is written without --apply. With it: only the papers named in PAPERS, only the spec keys listed above (other specs
of the row are kept), and the sheet picture. A paper that already has a MEASURED / SUPPLIER value for a key keeps it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PAPER_MM = {"A4": (210.0, 297.0), "A5": (148.0, 210.0), "A6": (105.0, 148.0)}
NOTE = "Lấy từ ảnh của nhà bán (scripts/prepare_paper_looks.py), chưa đo trên giấy thật."
# code -> (photo file, how to read it)
#   solid: one colour, only the tone is taken        flat: the picture IS the sheet, flat and upright
#   stack: a product photo of a stack on a white table, straightened to the sheet
PAPERS = {
    "MAU_CAM_A4": ("cam.jpg", "solid"), "MAU_DO_A4": ("do.jpg", "solid"), "MAU_HONGPHAN_A4": ("hongphan.jpg", "solid"),
    "MAU_TIM_A4": ("tim.jpg", "solid"), "MAU_VANGNHAT_A4": ("vangnhat.jpg", "solid"), "MAU_XAM_A4": ("xam.jpg", "solid"),
    "MAU_XANHDUONG_A4": ("xanhduong.jpg", "solid"), "MAU_XANHNGOC_A4": ("xanhngoc.jpg", "solid"),
    "THU_LAVENDER_A5": ("lavender.jpg", "flat"), "THU_HOAHONG_A5": ("rose.jpg", "flat"),
    "KRAFT_VINTAGE1_A5": ("vintage1.jpg", "stack"), "KRAFT_VINTAGE2_A5": ("vintage2.jpg", "stack"),
    "KRAFT_VINTAGE3_A5": ("vintage3.jpg", "stack"), "VINTAGE_CO1_A5": ("vintageold.jpg", "stack"),
    "VINTAGE_CO2_A5": ("vintageold2.jpg", "stack"),
}
SIZES = {c: c.rsplit("_", 1)[1] for c in PAPERS}
FACE_HEIGHT_PX = 1050            # A5 at 5 px/mm, the size a sketch is drawn at


# ---------------------------------------------------------------------------------------------- colour of a plain sheet
def tone_of(bgr: np.ndarray) -> str:
    """The sheet's colour: the colour most of the photo has. A seller's mark, a pen lying on the sheet and the shade towards
    a corner are a minority of the pixels and far from that colour."""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    centre = np.median(lab, axis=0)
    near = np.linalg.norm(lab - centre, axis=1) < 14.0
    mean = lab[near].mean(axis=0) if near.sum() > len(lab) * 0.2 else centre
    b, g, r = cv2.cvtColor(np.uint8([[mean]]), cv2.COLOR_LAB2BGR)[0, 0]
    return f"#{int(r):02X}{int(g):02X}{int(b):02X}"


# ---------------------------------------------------------------------------------------------- one sheet, flat
def trim_border(bgr: np.ndarray) -> np.ndarray:
    """Cut a white frame around a flat picture of the sheet (rows / columns that are nearly all white)."""
    white = (bgr.min(axis=2) > 244)
    rows, cols = white.mean(axis=1) < 0.97, white.mean(axis=0) < 0.97
    if rows.sum() < bgr.shape[0] * 0.5 or cols.sum() < bgr.shape[1] * 0.5:
        return bgr
    ys, xs = np.where(rows)[0], np.where(cols)[0]
    return bgr[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]


def _sheet_mask(bgr: np.ndarray) -> np.ndarray:
    """The paper on the white table (255 = paper)."""
    mask = (bgr.max(axis=2) < 235).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise ValueError("no sheet found on the white table")
    out = np.zeros_like(mask)
    cv2.drawContours(out, [max(contours, key=cv2.contourArea)], -1, 255, -1)
    return out


def _ruling_angle(bgr: np.ndarray, mask: np.ndarray) -> float | None:
    """How far the printed lines of the top sheet are turned from level, in degrees (None: no lines seen)."""
    grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    k = max(9, int(round(grey.shape[0] * 0.012)) | 1)
    dark = cv2.subtract(cv2.morphologyEx(grey, cv2.MORPH_CLOSE, np.ones((k, 1), np.uint8)), grey)
    inside = cv2.erode(mask, np.ones((15, 15), np.uint8))
    binary = ((dark > max(6, float(dark[inside > 0].mean()) * 2.5)) & (inside > 0)).astype(np.uint8) * 255
    lines = cv2.HoughLinesP(binary, 1, np.pi / 720, threshold=60, minLineLength=int(grey.shape[1] * 0.18), maxLineGap=8)
    if lines is None:
        return None
    angles = [np.degrees(np.arctan2(y2 - y1, x2 - x1)) for x1, y1, x2, y2 in lines.reshape(-1, 4)]
    angles = [a for a in angles if abs(a) < 20]
    return float(np.median(angles)) if len(angles) >= 4 else None


def _corners(mask: np.ndarray) -> np.ndarray | None:
    """The four corners of the paper's outline (top-left, top-right, bottom-right, bottom-left), or None."""
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    peri = cv2.arcLength(hull, True)
    for eps in (0.01, 0.015, 0.02, 0.03, 0.04, 0.06):
        quad = cv2.approxPolyDP(hull, eps * peri, True)
        if len(quad) == 4:
            pts = quad.reshape(4, 2).astype(np.float32)
            s, d = pts.sum(axis=1), pts[:, 0] - pts[:, 1]
            return np.float32([pts[s.argmin()], pts[d.argmax()], pts[s.argmax()], pts[d.argmin()]])
    return None


def _by_corners(bgr: np.ndarray, mask: np.ndarray, size: str) -> tuple[np.ndarray, float] | None:
    """The outline's four corners pulled to a rectangle of the paper's proportion. Returns the picture and how far its
    printed lines are still off level (degrees; 0 without lines): a large value means the outline was not the sheet's."""
    quad = _corners(mask)
    if quad is None:
        return None
    w_mm, h_mm = PAPER_MM[size]
    out_h = int(round(max(np.linalg.norm(quad[3] - quad[0]), np.linalg.norm(quad[2] - quad[1])) * 2))
    out_w = int(round(out_h * w_mm / h_mm))
    target = np.float32([[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]])
    flat = cv2.warpPerspective(bgr, cv2.getPerspectiveTransform(quad, target), (out_w, out_h), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE)
    angle = _ruling_angle(flat, np.full(flat.shape[:2], 255, np.uint8)) or 0.0
    if 0.15 < abs(angle) <= MAX_LEFTOVER_DEG:
        m = cv2.getRotationMatrix2D((out_w / 2, out_h / 2), angle, 1.0)
        flat = cv2.warpAffine(flat, m, (out_w, out_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    inset = max(2, int(round(out_w * 0.012)))                  # the rim: shadow, the sheets underneath
    return flat[inset:out_h - inset, inset:out_w - inset], abs(angle)


def _by_lines(bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """For a stack fanned out so far that its outline is not the sheet's: the photo is turned until the printed lines are
    level and cut to the part that is paper all the way across. The sheet's own margins are partly lost."""
    angle = _ruling_angle(bgr, mask) or 0.0
    h, w = bgr.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    upright = cv2.warpAffine(bgr, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    level = cv2.warpAffine(mask, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0) > 0
    ys = np.where(level.sum(axis=1) > 0.5 * level.sum(axis=1).max())[0]
    xs = np.where(level.sum(axis=0) > 0.5 * level.sum(axis=0).max())[0]
    body = level[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    rows, cols = np.where(body.mean(axis=1) > 0.93)[0], np.where(body.mean(axis=0) > 0.93)[0]
    if len(rows) < body.shape[0] * 0.6 or len(cols) < body.shape[1] * 0.6:
        rows, cols = np.arange(body.shape[0]), np.arange(body.shape[1])
    y0, y1, x0, x1 = ys[0] + rows[0], ys[0] + rows[-1], xs[0] + cols[0], xs[0] + cols[-1]
    inset = max(2, int(round(min(y1 - y0, x1 - x0) * 0.008)))
    return upright[y0 + inset:y1 - inset, x0 + inset:x1 - inset]


MAX_LEFTOVER_DEG = 4.0          # lines still further off level after the corners: the outline was not the sheet's


def straighten_stack(bgr: np.ndarray, size: str) -> np.ndarray:
    """The sheet of a product photo (a stack lying askew on a white table, seen a little from the side), flat and upright.
    Either way the cut follows the stack, not the top sheet's own edges, so the scale is only approximate; what is left
    of the white table at the rim is painted in the paper's colour."""
    mask = _sheet_mask(bgr)
    found = _by_corners(bgr, mask, size)
    flat = found[0] if found is not None and found[1] <= MAX_LEFTOVER_DEG else _by_lines(bgr, mask)
    table = flat.min(axis=2) > 228
    if 0 < table.mean() < 0.08:
        paper = np.median(flat[~table], axis=0).astype(np.uint8)
        flat = flat.copy()
        flat[cv2.dilate(table.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = paper
    return flat


def to_sheet(bgr: np.ndarray, size: str) -> np.ndarray:
    """Cut to the proportion of the paper size (evenly from the longer side) and bring to the drawing size."""
    w_mm, h_mm = PAPER_MM[size]
    h, w = bgr.shape[:2]
    if w * h_mm > h * w_mm:
        keep = int(round(h * w_mm / h_mm))
        bgr = bgr[:, (w - keep) // 2:(w - keep) // 2 + keep]
    else:
        keep = int(round(w * h_mm / w_mm))
        bgr = bgr[(h - keep) // 2:(h - keep) // 2 + keep]
    out_h = FACE_HEIGHT_PX if size != "A4" else 1485
    out_w = int(round(out_h * w_mm / h_mm))
    return cv2.resize(bgr, (out_w, out_h), interpolation=cv2.INTER_CUBIC if bgr.shape[0] < out_h else cv2.INTER_AREA)


# ---------------------------------------------------------------------------------------------- the printed ruling
def ruling_of(face: np.ndarray, size: str) -> dict | None:
    """The horizontal printed lines of a flat sheet picture: {pitch_mm, first_mm, last_mm, left_mm, right_mm, lines}.
    A line is a row that is darker than the paper around it across most of the middle of the sheet; the lines must be
    evenly spaced (their gaps agree within 12%), or nothing is returned."""
    w_mm, h_mm = PAPER_MM[size]
    h, w = face.shape[:2]
    grey = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY).astype(np.float32)
    k = max(9, int(round(h * 0.012)) | 1)
    around = cv2.morphologyEx(grey, cv2.MORPH_CLOSE, np.ones((k, 1), np.uint8))      # the paper without thin dark rows
    dark = np.clip(around - grey, 0, None)
    band = dark[:, int(w * 0.3):int(w * 0.7)]
    profile = cv2.GaussianBlur(np.median(band, axis=1).reshape(-1, 1), (1, 5), 0).ravel()
    level = max(profile.mean() + 1.5 * profile.std(), 2.0)
    peaks = [i for i in range(2, h - 2) if profile[i] >= level and profile[i] == profile[i - 2:i + 3].max()]
    merged: list[int] = []
    for p in peaks:                                   # one line, a few rows thick
        if merged and p - merged[-1] <= 3:
            if profile[p] > profile[merged[-1]]:
                merged[-1] = p
        else:
            merged.append(p)
    if len(merged) < 4:
        return None
    gaps = np.diff(merged)
    pitch = float(np.median(gaps))
    if pitch < h * 0.015:
        return None
    # keep the longest run of lines whose gaps agree with the median pitch (a decoration can add stray rows)
    best, cur = [], [merged[0]]
    for a, b in zip(merged, merged[1:]):
        if abs((b - a) - pitch) <= 0.12 * pitch:
            cur.append(b)
        else:
            best, cur = max(best, cur, key=len), [b]
    run = max(best, cur, key=len)
    if len(run) < 4:
        return None
    idx = np.arange(len(run))
    pitch_px, first_px = np.polyfit(idx, np.array(run, np.float64), 1)       # the evenly spaced grid closest to the lines
    rows = dark[[int(round(first_px + i * pitch_px)) for i in idx]]
    inked = np.median(rows, axis=0) >= max(level * 0.5, 1.0)                 # columns where most of the lines are printed
    xs = np.where(inked)[0]
    mm = h_mm / h
    return {"pitch_mm": round(float(pitch_px * mm), 2), "first_mm": round(float(first_px * mm), 1),
            "last_mm": round(float((first_px + (len(run) - 1) * pitch_px) * mm), 1), "lines": len(run),
            "left_mm": round(float(xs[0]) * w_mm / w, 1) if len(xs) else None,
            "right_mm": round((w - 1 - float(xs[-1])) * w_mm / w, 1) if len(xs) else None}


def specs_from(ruling: dict, size: str) -> dict[str, float]:
    """The layout specs of a ruled sheet. Text stands ON the lines, so the top margin only keeps the text off the edge;
    the bottom margin lets the last printed line be written on (room for the letters' tails under it)."""
    h_mm = PAPER_MM[size][1]
    tail = 0.33 * ruling["pitch_mm"] / 1.9
    out = {"line_pitch_mm": ruling["pitch_mm"], "first_line_mm": ruling["first_mm"],
           "margin_top_mm": 5.0, "margin_bottom_mm": round(max(5.0, h_mm - ruling["last_mm"] - tail - 1.0), 1)}
    if ruling["left_mm"] is not None:
        out["margin_left_mm"], out["margin_right_mm"] = max(5.0, ruling["left_mm"]), max(5.0, ruling["right_mm"])
    return out


def work_out(folder: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for code, (name, kind) in PAPERS.items():
        bgr = cv2.imread(str(folder / name))
        if bgr is None:
            out[code] = {"error": f"{name} not found / not an image"}
            continue
        size = SIZES[code]
        if kind == "solid":
            out[code] = {"kind": kind, "specs": {"tone_hex": tone_of(bgr)}}
            continue
        sheet = trim_border(bgr) if kind == "flat" else straighten_stack(bgr, size)
        face = to_sheet(sheet, size)
        ruling = ruling_of(face, size)
        specs: dict = {"tone_hex": tone_of(face)}
        if ruling:
            specs.update(specs_from(ruling, size))
        out[code] = {"kind": kind, "face": face, "ruling": ruling, "specs": specs}
    return out


def picture(code: str, item: dict) -> np.ndarray:
    """For the eye: the sheet with the lines found (red) and the writing area (green)."""
    size = SIZES[code]
    w_mm, h_mm = PAPER_MM[size]
    if "face" not in item:
        hexa = item["specs"]["tone_hex"]
        img = np.full((420, 300, 3), (int(hexa[5:7], 16), int(hexa[3:5], 16), int(hexa[1:3], 16)), np.uint8)
        cv2.putText(img, hexa, (10, 400), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    else:
        img = item["face"].copy()
        k = img.shape[0] / h_mm
        r, s = item.get("ruling"), item["specs"]
        if r:
            for i in range(r["lines"]):
                y = int(round((r["first_mm"] + i * r["pitch_mm"]) * k))
                cv2.line(img, (0, y), (18, y), (0, 0, 255), 2)
            cv2.rectangle(img, (int(s.get("margin_left_mm", 5) * k), int(s["margin_top_mm"] * k)),
                          (int((w_mm - s.get("margin_right_mm", 5)) * k), int((h_mm - s["margin_bottom_mm"]) * k)), (0, 160, 0), 1)
        img = cv2.resize(img, (300, 420))
    cv2.putText(img, code, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3)
    cv2.putText(img, code, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
    return img


def apply(found: dict[str, dict]) -> None:
    from sqlalchemy import text

    from app.db.session import get_engine
    from app.domain import material_specs
    from app.integrations.storage import get_media_storage
    from app.services import catalog_media, paper_look
    media = get_media_storage()
    with get_engine().begin() as c:
        for code, item in found.items():
            if "error" in item:
                print(code, "SKIPPED:", item["error"])
                continue
            row = c.execute(text("select id, specs, face_path from paper_types where code = :c for update"), {"c": code}).first()
            if row is None:
                print(code, "SKIPPED: no such paper")
                continue
            specs = dict(row.specs or {})
            for key, value in item["specs"].items():
                if specs.get(key, {}).get("source") in ("MEASURED", "SUPPLIER"):
                    continue                              # a real value is never replaced by one from a photo
                specs[key] = {"value": value, "source": "ASSUMED", "note": NOTE}
            specs = material_specs.validate("paper", specs)
            params = {"s": json.dumps(specs, ensure_ascii=False), "i": row.id}
            if "face" in item:
                ok, buf = cv2.imencode(".png", item["face"])
                stored, w, h = catalog_media.normalise(buf.tobytes(), max_side=paper_look.FACE_MAX_SIDE)
                path = catalog_media.object_path("paper", row.id, stored, prefix="face-")
                media.write(path, stored, catalog_media.CONTENT_TYPE, max_age=86400)
                c.execute(text("update paper_types set specs = cast(:s as jsonb), face_path = :p, face_updated_at = now() where id = :i"),
                          {**params, "p": path})
                print(code, "face", f"{w}x{h}", path, "| specs:", {k: v["value"] for k, v in specs.items()})
                if row.face_path and row.face_path != path:
                    media.delete(row.face_path)
            else:
                c.execute(text("update paper_types set specs = cast(:s as jsonb) where id = :i"), params)
                print(code, "| specs:", {k: v["value"] for k, v in specs.items()})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", required=True, type=Path, help="folder with the photos named in PAPERS")
    ap.add_argument("--out", required=True, type=Path, help="folder for the report and the pictures to look at")
    ap.add_argument("--apply", action="store_true", help="write to the database and the media bucket of the environment")
    args = ap.parse_args()
    found = work_out(args.dir)
    args.out.mkdir(parents=True, exist_ok=True)
    tiles = []
    for code, item in found.items():
        if "error" in item:
            print(code, "ERROR", item["error"])
            continue
        print(code, item["kind"], item["specs"], "| ruling:", item.get("ruling"))
        if "face" in item:
            cv2.imwrite(str(args.out / f"{code}.png"), item["face"])
        tiles.append(picture(code, item))
    rows = [np.hstack(tiles[i:i + 5] + [np.full_like(tiles[0], 40)] * (5 - len(tiles[i:i + 5]))) for i in range(0, len(tiles), 5)]
    cv2.imwrite(str(args.out / "overview.jpg"), np.vstack(rows))
    if args.apply:
        apply(found)
    else:
        print("\nDry run: nothing written. Look at", args.out / "overview.jpg")


if __name__ == "__main__":
    main()
