#!/usr/bin/env python3
"""Gantt chart of the project plan (Report 2 section 3, Figure 1): five iterations, four demos, the defence and the
submission of the reports. Dates are those of Report 2 Table 4. Also writes 01-gantt.puml (PlantUML mirror).
Run: python3 01-gantt.py   Writes 01-gantt.png and 01-gantt.puml"""
import os
from datetime import date
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
START = date(2026, 9, 17)
ITER = [   # (label, first day, last day)
    ("It1 - FR3 writes a stored template line (WF-03)", date(2026, 9, 17), date(2026, 10, 7)),
    ("It2 - Customer orders, Staff accepts, Manager schedules (WF-01, WF-02)", date(2026, 10, 8), date(2026, 10, 28)),
    ("It3 - Quotation, deposit and delivery of an order (WF-01, WF-02)", date(2026, 10, 29), date(2026, 11, 18)),
    ("It4 - Photo to strokes, supervised run with force module (WF-01, WF-03)", date(2026, 11, 19), date(2026, 12, 2)),
    ("It5 - Acceptance: one Copy-Restore and one Template order (WF-01, WF-02)", date(2026, 12, 3), date(2026, 12, 9)),
]
MILE = [   # (label, day, kind)
    ("Demo 1: WF-03 template line", date(2026, 10, 7), "demo"),
    ("Demo 2: WF-01/02 accept and schedule", date(2026, 10, 28), "demo"),
    ("Demo 3: WF-01/02 quotation, deposit, delivery", date(2026, 11, 18), "demo"),
    ("Demo 4: WF-01/03 photo order, supervised run", date(2026, 12, 2), "demo"),
    ("Defence 10/12: acceptance orders (demo list)", date(2026, 12, 10), "demo"),
    ("Reports 1-7, code tag, IoT record, test report (09/12)", date(2026, 12, 9), "rep"),
]
W, H = 1300, 600
X0, X1 = 430, 1250          # time axis from week 1 (17/09) to week 14 (17/12)
Y0, ROW = 70, 40
PX = (X1 - X0) / (13 * 7)   # units per day
x_of = lambda d, end=False: X0 + ((d - START).days + (1 if end else 0)) * PX
cv = Canvas(W, H)
cv.text((X0 + X1) / 2, 24, "Gantt chart - AI-VHRS iterations and milestones (12 weeks)", size=11)
rows = len(ITER) + len(MILE)
ybot = Y0 + rows * ROW + 12
for w in range(14):                                     # weekly grid and labels
    x = X0 + w * 7 * PX
    cv.line([(x, Y0 - 8), (x, ybot)], color="#cccccc", lw=0.6, z=1)
    d = date.fromordinal(START.toordinal() + 7 * w)
    cv.text(x, ybot + 14, f"W{w + 1}\n{d.day:02d}/{d.month:02d}", size=7)
cv.line([(X0, Y0 - 8), (X0, ybot)], lw=1.0)
cv.line([(X0, ybot), (X1, ybot)], lw=1.0)
for i, (lab, a, b) in enumerate(ITER):
    yc = Y0 + (i + 0.5) * ROW
    cv.text(X0 - 10, yc, lab, size=7.5, ha="right")
    cv.rect(x_of(a), yc - 13, x_of(b, True) - x_of(a), 26, fc="#2e6f9e", ec="#1d4b6e", lw=1.0, z=3)
ysep = Y0 + len(ITER) * ROW
cv.line([(0, ysep), (X1 + 10, ysep)], color=GREY, lw=0.8, z=1)
for j, (lab, d, kind) in enumerate(MILE):
    yc = ysep + (j + 0.5) * ROW
    cv.text(X0 - 10, yc, lab, size=7.5, ha="right")
    x = x_of(d, True) - PX / 2
    cv.poly([(x, yc - 10), (x + 10, yc), (x, yc + 10), (x - 10, yc)], fc=("#2f8a57" if kind == "demo" else "#c97a1f"), ec=INK, lw=1.0, z=4)
ly = ybot + 48
cv.poly([(X1 - 150, ly - 7), (X1 - 143, ly), (X1 - 150, ly + 7), (X1 - 157, ly)], fc="#2f8a57", ec=INK, z=4)
cv.text(X1 - 136, ly, "Demo", size=7.5, ha="left")
cv.poly([(X1 - 80, ly - 7), (X1 - 73, ly), (X1 - 80, ly + 7), (X1 - 87, ly)], fc="#c97a1f", ec=INK, z=4)
cv.text(X1 - 66, ly, "Report or record", size=7.5, ha="left")
cv.save(os.path.join(HERE, "01-gantt.png"))

with open(os.path.join(HERE, "01-gantt.puml"), "w") as f:
    f.write("@startgantt\nprintscale weekly\nProject starts 2026-09-17\n")
    for i, (lab, a, b) in enumerate(ITER):
        f.write(f"[{lab.replace(' - ', ': ')}] starts {a.isoformat()} and ends {b.isoformat()}\n")
    for lab, d, kind in MILE:
        f.write(f"[{lab}] happens {d.isoformat()}\n")
    f.write("@endgantt\n")
print("ok")
