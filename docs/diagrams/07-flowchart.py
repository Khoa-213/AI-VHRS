#!/usr/bin/env python3
"""Flowchart of Algorithm 1: OT-1 stroke recovery (generate_ot1 / recover_page in BE/app/services/stroke_ai). Step numbers = pseudocode lines in the report.
Right-angled only. Decision text sits outside the diamonds. Writes 07-flowchart-ot1.png and .mmd."""
import os
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1180, 1270
cv = Canvas(W, H)
cv.text(W / 2, 20, "Flowchart - Algorithm 1: OT-1 stroke recovery from a page photo", size=13, weight="bold")
MMD = ["flowchart TD"]
CX = 380          # main column
BW, BH = 300, 38
DW, DH = 70, 34   # half sizes of a diamond


def term(x, y, label, w=150):
    cv.rect(x - w / 2, y - 14, w, 28, fc=FILL2, ec=GREY)
    cv.text(x, y, label, size=8, weight="bold")


def proc(x, y, n, label, w=BW, h=BH, fc="white"):
    cv.rect(x - w / 2, y - h / 2, w, h, fc=fc, ec=GREY)
    cv.text(x - w / 2 + 14, y, str(n), size=8, weight="bold")
    cv.text(x - w / 2 + 34, y, label, size=7.3, ha="left")
    return (x, y - h / 2, y + h / 2, w)


def dec(x, y, q, n):
    cv.poly([(x, y - DH), (x + DW, y), (x, y + DH), (x - DW, y)], fc="white", ec=GREY)
    cv.text(x, y, str(n), size=8, weight="bold")


def down(x, y1, y2):
    cv.arrow([(x, y1), (x, y2)])


ys = {}
y = 52
term(CX, y, "Start: photos of the order (page list)", w=280)
y += 14; down(CX, y, y + 22); y += 22 + 19
rows = [
    (1, "Take the next page photo; decode and orient it (EXIF)"),
    (2, "Find the paper and warp it flat (homography); v1: downscale only"),
    (3, "Remove ruling, folds, edge shadow, blobs, tears, colour"),
    (4, "Binarise the ink; v2: warn LOW_RESOLUTION (line < 2.5 px); v1: deskew"),
]
for n, t in rows:
    proc(CX, y, n, t, w=BW + 150)
    down(CX, y + BH / 2, y + BH / 2 + 18)
    y += BH + 18
# decision 5: paper edge sure?
yd5 = y - 19 + DH
dec(CX, yd5, "", 5)
cv.text(CX + DW + 8, yd5 - 26, "Is the paper edge sure?", size=7.3, ha="left", weight="bold")
cv.text(CX + DW + 8, yd5 - 10, "edge unsure (PAPER_EDGE_UNSURE)", size=7, ha="left")
cv.text(CX + DW + 8, yd5 + 4, "retry with the bright region of the photo;", size=7, ha="left")
cv.text(CX + DW + 8, yd5 + 16, "if still unsure, warn and continue", size=7, ha="left")
cv.text(CX - 6, yd5 + DH + 10, "sure", size=7, ha="right")
down(CX, yd5 + DH, yd5 + DH + 18)
y = yd5 + DH + 18 + BH / 2
proc(CX, y, 6, "trace(ink): thin the ink to a 1-pixel skeleton (Zhang-Suen)", w=BW + 150)
down(CX, y + BH / 2, y + BH / 2 + 18); y += BH + 18
proc(CX, y, 7, "Build the skeleton graph; prune short spurs; pair edges; assemble paths", w=BW + 150)
down(CX, y + BH / 2, y + BH / 2 + 18); y += BH + 18
proc(CX, y, 8, "Drop paths shorter than 2 points", w=BW + 150)
yb8 = y
y += BH / 2 + 18
# decision 9: any strokes?
yd9 = y + DH
down(CX, y - 18, yd9 - DH)
dec(CX, yd9, "", 9)
cv.text(CX + DW + 8, yd9 - 22, "Is any stroke left after step 8?", size=7.3, ha="left", weight="bold")
cv.text(CX + DW + 8, yd9 - 6, "no stroke left", size=7, ha="left")
cv.text(CX - 6, yd9 + DH + 10, "strokes found", size=7, ha="right")
# error end right
ex = CX + 320
cv.line([(CX + DW, yd9), (ex - 90, yd9)]); cv.arrow([(ex - 90, yd9), (ex - 90, yd9 + 14)])
term(ex - 90 + 0, yd9 + 28, "Error NO_STROKES_FOUND (422)", w=250)
down(CX, yd9 + DH, yd9 + DH + 18)
y = yd9 + DH + 18
yd10 = y + DH
dec(CX, yd10, "", 10)
down(CX, y, yd10 - DH)
cv.text(CX + DW + 8, yd10 - 22, "Is the stroke count within the limit?", size=7.3, ha="left", weight="bold")
cv.text(CX + DW + 8, yd10 - 6, "more than MAX_STROKES (4000)", size=7, ha="left")
cv.text(CX - 6, yd10 + DH + 10, "within the limit", size=7, ha="right")
cv.line([(CX + DW, yd10), (ex - 90, yd10)]); cv.arrow([(ex - 90, yd10), (ex - 90, yd10 + 14)])
term(ex - 90, yd10 + 28, "Error IMAGE_TOO_NOISY", w=250)
down(CX, yd10 + DH, yd10 + DH + 18)
y = yd10 + DH + 18 + BH / 2
proc(CX, y, 11, "Smooth, simplify and orient each stroke; put the strokes in reading order", w=BW + 150)
down(CX, y + BH / 2, y + BH / 2 + 18); y += BH + 18
proc(CX, y, 12, "Place on the sheet (or fit with a margin); set the region confidence = min(fit, contrast)", w=BW + 150)
down(CX, y + BH / 2, y + BH / 2 + 18); y += BH + 18
# decision 13: more pages
yd13 = y + 0 + DH - 18
dec(CX, yd13, "", 13)
cv.text(CX + DW + 8, yd13 - 22, "Is there another page photo?", size=7.3, ha="left", weight="bold")
cv.text(CX + DW + 8, yd13 - 6, "another page", size=7, ha="left")
cv.text(CX - 6, yd13 + DH + 10, "no more pages", size=7, ha="right")
# loop back (right side, right-angled)
lx = CX + 420
cv.line([(CX + DW, yd13), (lx, yd13), (lx, 52 + 14 + 22 + 19 - BH / 2 - 10), (CX - 0, 52 + 14 + 22 + 19 - BH / 2 - 10)])
cv.arrow([(CX, 52 + 14 + 22 + 19 - BH / 2 - 10), (CX, 52 + 14 + 22 + 19 - BH / 2)])
down(CX, yd13 - DH - 0, yd13 - DH) if False else None
down(CX, y - 18 + 0, yd13 - DH)
down(CX, yd13 + DH, yd13 + DH + 18)
y = yd13 + DH + 18 + BH / 2
proc(CX, y, 14, "Mean similarity; order the pages (_order_ot1); compute metrics", w=BW + 150)
down(CX, y + BH / 2, y + BH / 2 + 18); y += BH + 18
proc(CX, y, 15, "Add warning UNCERTAIN_REGIONS if restored regions are unsure; suggest complexity", w=BW + 150)
down(CX, y + BH / 2, y + BH / 2 + 18); y += BH + 18
proc(CX, y, 16, "Return the stroke set, regions, metrics and warnings", w=BW + 150)
down(CX, y + BH / 2, y + BH / 2 + 18); y += BH + 18 + 4
term(CX, y, "End: sketch strokes ready for review", w=290)
YEND = y + 40
cv.text(60, YEND + 20, "Before step 1: NO_ORIGINAL_IMAGE (no photo) and AI_TOO_MANY_PAGES (more than 5 photos) end the run; INVALID_IMAGE (unreadable photo) ends it in step 1. Steps 3 and 5 are v2 only.", size=7, ha="left")
cv.text(60, YEND + 34, "v1 and v2 share steps 6 to 16; v2 is the default engine (setting ot1_recovery_engine).", size=7, ha="left")
cv.save(os.path.join(HERE, "07-flowchart-ot1.png"))
print(YEND)
open(os.path.join(HERE, "07-flowchart-ot1.mmd"), "w").write("""flowchart TD
  S([Start]) --> A1[1 decode and orient]
  A1 --> A2[2 find paper, warp flat]
  A2 --> A3[3 remove ruling folds shadow blobs]
  A3 --> A4[4 binarise ink]
  A4 --> D5{5 paper edge sure?}
  D5 -- no --> R[retry once, warn PAPER_EDGE_UNSURE] --> A6
  D5 -- yes --> A6[6 skeleton Zhang-Suen]
  A6 --> A7[7 graph, prune spurs, assemble]
  A7 --> A8[8 drop short paths]
  A8 --> D9{9 strokes left?}
  D9 -- no --> E1([NO_STROKES_FOUND])
  D9 -- yes --> D10{10 too many?}
  D10 -- yes --> E2([IMAGE_TOO_NOISY])
  D10 -- no --> A11[11 smooth, simplify, order]
  A11 --> A12[12 place, region confidence]
  A12 --> D13{13 another page?}
  D13 -- yes --> A1
  D13 -- no --> A14[14 mean similarity, order, metrics]
  A14 --> A15[15 warning UNCERTAIN_REGIONS, complexity]
  A15 --> A16[16 return]
  A16 --> T([End])
""")
