#!/usr/bin/env python3
"""Context diagram of AI-VHRS (Report 1 Figure 1, reused in Report 3 Figure 1).
The system is one black box (an ellipse); every arrow carries the data exchanged, not an operation.
Lines are right-angled (horizontal and vertical only), as in the drawing rules.
Run: python3 00-context.py   Writes 00-context.png"""
import os
from matplotlib.patches import Ellipse
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1500, 640
cv = Canvas(W, H, dpi=200)
cv.text(W / 2, 22, "Context diagram - AI-VHRS", size=13, weight="bold")

CX, CY, A, B = 750, 330, 170, 105          # the black box: ellipse centre and radii
cv.ax.add_patch(Ellipse((CX, CY), 2 * A, 2 * B, fc=FILL2, ec=INK, lw=1.4, zorder=4))
cv.text(CX, CY - 12, "AI-VHRS", size=13, weight="bold")
cv.text(CX, CY + 12, "AI-Assisted Vietnamese\nHandwriting Reproduction System", size=7.5)

AW, AH, LX, RX = 170, 56, 20, 1310           # actor box size, left x, right x
G, OFF = 20, 10                               # spacing of the arrows on the ellipse, offset of the two lines of an actor
LBL_L, LBL_R = 345, 1155                      # x of the label column
CH0, CH_STEP = 520, 14                        # first channel x and spacing

# (name, y, flow to the system [label] , flow from the system [label]) ; left = people, right = external systems
left = [
    ("Customer", -220, "order details, images,\ntext, approvals", "price, sketch, quotation,\nstatus, result photos"),
    ("Staff", -110, "order decisions, sketch\nedits, quotation", "order queue, AI sketch,\npayment records"),
    ("Technical Staff", 0, "calibration, run commands,\nphotos, incidents", "assigned jobs, simulation,\nrun status"),
    ("Manager", 110, "prices, deposit,\nmaterials, schedule", "job schedule, failed jobs,\ndashboard data"),
    ("Admin", 220, "accounts, roles, settings", "audit log"),
]
right = [   # upper line = system -> external, lower line = external -> system
    ("Payment gateway\n(external system)", -165, "payment request", "payment result"),
    ("Carrier\n(external system)", -55, "shipment request", "shipping fee,\ntracking status"),
    ("Email service\n(external system)", 55, "notification messages", None),
    ("Fairino FR3 robot\n(external system)", 165, "motion commands", "pose, state, telemetry"),
]


def edge(t, sign):
    """x where the horizontal line at height t meets the ellipse (sign -1 = left side, +1 = right side)."""
    return CX + sign * A * (1 - ((t - CY) / B) ** 2) ** 0.5


def clean(pts):
    out = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) > 0.01 or abs(p[1] - out[-1][1]) > 0.01:
            out.append(p)
    return out


def flows(items, left_side):
    """-> list of flows (actor y of the line, label, direction 'to'/'from' the system, group 'u'/'l', rank in group)"""
    res = []
    for name, dy, a, b in items:
        yc = CY + dy
        up, lo = yc - OFF, yc + OFF
        if left_side:      # upper line: actor -> system ; lower line: system -> actor
            lines = [(up, a, "to"), (lo, b, "from")]
        else:              # upper line: system -> external ; lower line: external -> system
            lines = [(up, a, "from"), (lo, b, "to")]
        for y, lab, d in lines:
            if lab:
                res.append(dict(y=y, lab=lab, d=d, name=name, yc=yc))
    return res


def draw(items, left_side):
    sign = -1 if left_side else 1
    fl = flows(items, left_side)
    upper = [f for f in fl if f["y"] < CY]
    lower = [f for f in fl if f["y"] >= CY]
    upper.sort(key=lambda f: f["y"])                    # farthest (top) first
    lower.sort(key=lambda f: -f["y"])                   # farthest (bottom) first
    nu, nl = len(upper), len(lower)
    for i, f in enumerate(upper):
        f["t"] = CY - (nu - i - 0.5) * G
        f["rank"] = i
    for j, f in enumerate(lower):
        f["t"] = CY + (nl - j - 0.5) * G
        f["rank"] = j
    n_ch = max(nu, nl)
    for f in fl:
        k = n_ch - 1 - f["rank"]                        # farthest flow gets the channel nearest the ellipse
        xl = CH0 + k * CH_STEP
        f["x"] = xl if left_side else 2 * CX - xl
    bx = LX + AW if left_side else RX                    # actor edge facing the system
    for name, dy, *_ in items:
        yc = CY + dy
        x0 = LX if left_side else RX
        cv.rect(x0, yc - AH / 2, AW, AH, fc=FILL, ec=GREY)
        cv.text(x0 + AW / 2, yc, name, size=9)
    for f in fl:
        pts = clean([(bx, f["y"]), (f["x"], f["y"]), (f["x"], f["t"]), (edge(f["t"], sign), f["t"])])
        if f["d"] == "from":
            pts = pts[::-1]
        cv.arrow(pts)
        lx = LBL_L if left_side else LBL_R
        if f["y"] == min(g["y"] for g in fl if g["name"] == f["name"]):      # upper line of the actor: label above
            cv.text(lx, f["y"] - 3, f["lab"], size=7.2, va="bottom")
        else:                                                                  # lower line: label below
            cv.text(lx, f["y"] + 3, f["lab"], size=7.2, va="top")


draw(left, True)
draw(right, False)
cv.save(os.path.join(HERE, "00-context.png"))
print("ok")
