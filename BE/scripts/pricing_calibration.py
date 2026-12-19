"""Price calibration (FR-29 / FR-30): the standard character, u_type from the machine's hourly rate, and K_cx as a time ratio.

OFFLINE and READ-ONLY: no database, no robot. It only runs the same sketch engine and writing-time model as the product.

    cd BE
    .venv/Scripts/python scripts/pricing_calibration.py                      # the standard character and the K_cx table
    .venv/Scripts/python scripts/pricing_calibration.py --u 300              # the hourly rate a given u_type stands for
    .venv/Scripts/python scripts/pricing_calibration.py --rate 200000        # u_type for a given hourly rate
    .venv/Scripts/python scripts/pricing_calibration.py --depreciation 3000000 --electricity 400000 --labour 6000000 \\
        --margin 2000000 --hours 120                                         # the hourly rate from its parts, then u_type

R_hour = (depreciation + electricity + supervising labour + profit margin) / running hours, all for the same period
(a month, say). The parts are the workshop's own figures: this script does not know them and invents none.
The Manager then enters u_type in the price list (FR-30).
"""
from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

BE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BE))

from app.services import pricing  # noqa: E402
from app.services.stroke_ai import engine, path_order, reference  # noqa: E402
from app.services.stroke_ai import text_to_stroke as tts  # noqa: E402
from app.services.stroke_ai import trajectory as tj  # noqa: E402

SIZES = (4, 5, 6, 8, 10, 12, 16, 20)
FONTS = ("futural", "rowmans", "scripts", "cursive")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--u", type=Decimal, help="a u_type (VND / character): print the hourly rate it stands for")
    ap.add_argument("--rate", type=Decimal, help="machine rate (VND / hour): print the u_type")
    for part in ("depreciation", "electricity", "labour", "margin"):
        ap.add_argument(f"--{part}", type=Decimal, default=None, help=f"{part} of the period (VND)")
    ap.add_argument("--hours", type=Decimal, help="running hours of the same period")
    ap.add_argument("--k", type=float, nargs=3, default=(1.0, 1.3, 1.6), metavar=("SIMPLE", "MEDIUM", "COMPLEX"))
    args = ap.parse_args()

    std = reference.standard()
    t = Decimal(str(std["t_ktc_sec"]))
    print("## Ký tự chuẩn (KTC)")
    print(f"- Trang chuẩn: {std['chars']} ký tự, mẫu {std['font_uri']}, chữ cao {std['font_size_mm']:g} mm, giấy {std['paper_size']}")
    print(f"- Nét {std['total_stroke_mm']:.0f} mm ({std['stroke_mm_per_char']} mm / ký tự), nhấc bút {std['pen_lift_count']} lần "
          f"({std['lifts_per_char']} / ký tự), di chuyển {std['travel_mm']:.0f} mm")
    print(f"- Thời gian máy: {std['seconds']} s -> t_KTC = {std['t_ktc_sec']} s / ký tự")
    print(f"- Mô hình thời gian: viết {tj.WRITE_SPEED_MM_S} mm/s, di chuyển {tj.TRAVEL_SPEED_MM_S:g} mm/s, "
          f"nhấc + hạ bút {tj.PEN_CYCLE_SEC} s / nét")

    rate = args.rate
    parts = {p: getattr(args, p) for p in ("depreciation", "electricity", "labour", "margin")}
    if any(v is not None for v in parts.values()):
        if args.hours is None or args.hours <= 0 or any(v is None for v in parts.values()):
            ap.error("the hourly rate needs --depreciation --electricity --labour --margin and --hours (> 0)")
        rate = sum(parts.values()) / args.hours
        print(f"\n## Đơn giá giờ máy\n- R_giờ = ({' + '.join(f'{v:,.0f}' for v in parts.values())}) / {args.hours} giờ = {rate:,.0f} đ / giờ")
    if rate is not None:
        print(f"\n## u_type\n- u = R_giờ x t_KTC / 3600 = {rate:,.0f} x {t} / 3600 = {pricing.u_from_hourly_rate(rate, t):,.0f} đ / ký tự")
    if args.u is not None:
        print(f"\n## Đơn giá giờ máy ứng với u = {args.u:,.0f} đ / ký tự\n- R_giờ = u x 3600 / t_KTC = "
              f"{pricing.hourly_rate_of_u(args.u, t):,.0f} đ / giờ")

    k = dict(zip(("SIMPLE", "MEDIUM", "COMPLEX"), args.k))
    chars = std["chars"]
    print(f"\n## K_cx theo tỉ số thời gian (cùng lá thư {chars} ký tự, giấy A4, K = {args.k[0]:g} / {args.k[1]:g} / {args.k[2]:g})")
    print("| Chữ cao (mm) | " + " | ".join(FONTS) + " |")
    print("|---|" + "---|" * len(FONTS))
    for size in SIZES:
        cells = []
        for font in FONTS:
            pages = tts.compose_text(reference.REF_TEXT, font_name=font, paper_size="A4", font_size_mm=size, seed=0)
            path_order.optimise_pages(pages)
            m = tj.compute_metrics(pages, reference.REF_PEN_V_MAX_MM_S)
            level, rec = engine.judge_complexity(order_type=engine.OrderType.OT3_TEMPLATE, pen_category="BALLPOINT", metrics=m,
                                                 chars=chars, has_canvas=False, similarity=None, k_levels=k)
            cells.append(f"{rec['ratio']:.2f} {level} ({m.estimated_writing_sec} s, {len(pages)} trang)")
        print(f"| {size} | " + " | ".join(cells) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
