#!/usr/bin/env python3
"""Figure 4 - Conceptual ERD of AI-VHRS (Report 4, section 2.1): business entities and relationships, crow's foot notation,
no data types, no keys, no junction tables. Run: python3 03-erd-conceptual.py"""
import os
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1790, 920
cv = Canvas(W, H)
cv.text(W / 2, 20, "Conceptual ERD - AI-VHRS", size=14, weight="bold")
BW, BH = 172, 80
PX, PY, X0, Y0 = 250, 160, 20, 48
E = {}


def ent(key, name, attrs, col, row, w=BW):
    cx = X0 + BW / 2 + PX * col + (70 if col >= 4 else 0)
    b = Box(name, cx - w / 2, Y0 + PY * row, w, BH)
    E[key] = b
    cv.rect(b.x, b.y, b.w, b.h, fc=FILL, ec=GREY)
    cv.rect(b.x, b.y, b.w, 22, fc=FILL2, ec=GREY)
    cv.text(b.cx, b.y + 11, name, size=8.8, weight="bold")
    cv.text(b.cx, b.y + 30, attrs, size=7.3, va="top", color="#333333", ls=1.2)


ent("notif", "Notification", "message\nchannel, read or not", 3, 0)
ent("tpl", "Template", "layout\nsample text", 1, 1)
ent("msg", "Message", "text\nsender, time", 2, 1)
ent("acc", "Account", "role, name, contact\nstatus", 3, 1)
ent("ai", "AI Assistant Session", "chat, consent\nproposed changes", 4, 1)
ent("style", "Handwriting Style", "owner, sample pages\napproval status", 0, 2)
ent("inp", "Order Input", "original image, text\nor canvas; quantity", 1, 2)
ent("ord", "Order", "type, status, deposit\ndelivery address, ETA", 3, 2, w=300)
ent("snap", "Production Snapshot", "frozen sketch and quotation\nsignature", 4, 2)
ent("job", "Production Job", "time slot, status\ntechnician", 5, 2)
ent("rob", "Robot", "model, status\ncalibration", 6, 2)
ent("mat", "Material Option", "paper type, pen type\nink colour", 6, 1)
ent("ship", "Shipment", "carrier, waybill\ntracking status", 0, 3)
ent("rev", "Review", "rating, comment", 1, 3)
ent("sk", "Sketch", "version, strokes\npaper size", 2, 3)
ent("quo", "Quotation", "version, total, expiry\nadjustment", 3, 3)
ent("pay", "Payment", "deposit, final, refund\namount, gateway, status", 4, 3)
ent("qc", "Quality Check", "photos, result\nscore", 5, 3)
ent("cmd", "Robot Command", "kind, status\nexpiry", 6, 3)
ent("pri", "Pricing Configuration", "version, rates\nthresholds", 3, 4)

ONE, OPT, MANY = "one_one", "zero_one", "zero_many"
# (a, side, off, b, side, off, mid, verb, card at a, card at b, label segment index)
Rl = [
 ("acc", "bottom", -55, "ord", "top", -75, None, "places (Customer)", ONE, MANY, 1),
 ("acc", "bottom", -15, "ord", "top", -35, None, "is assigned (Staff)", OPT, MANY, 1),
 ("acc", "left", 0, "msg", "right", 0, None, "writes", ONE, MANY, 0),
 ("ord", "left", -22, "msg", "bottom", 0, None, "is discussed in", ONE, MANY, 1),
 ("acc", "top", 0, "notif", "bottom", 0, None, "receives", ONE, MANY, 0),
 ("acc", "right", 0, "ai", "left", 0, None, "chats in", ONE, MANY, 0),
 ("ai", "bottom", 0, "ord", "top", 20, None, "helps fill in", MANY, OPT, 1),
 ("tpl", "bottom", 0, "inp", "top", 0, None, "is used by", OPT, MANY, 0),
 ("style", "right", 0, "inp", "left", 0, None, "is used by", OPT, MANY, 0),
 ("inp", "right", 18, "ord", "left", 18, None, "belongs to", MANY, ONE, 0),
 ("ord", "bottom", -70, "sk", "top", 0, None, "is prepared as", ONE, MANY, 1),
 ("sk", "right", 0, "quo", "left", 0, None, "is priced in", ONE, MANY, 0),
 ("ord", "bottom", 0, "quo", "top", 0, None, "is quoted by", ONE, MANY, 0),
 ("pri", "top", 0, "quo", "bottom", 0, None, "prices", ONE, MANY, 0),
 ("ord", "bottom", 70, "pay", "top", 0, None, "is paid by", ONE, MANY, 1),
 ("ord", "right", 0, "snap", "left", 0, None, "is frozen in", ONE, MANY, 0),
 ("snap", "right", 0, "job", "left", 0, None, "authorises", ONE, MANY, 0),
 ("ord", "top", 95, "job", "top", 0, None, "is produced in", ONE, MANY, 1),
 ("rob", "left", 0, "job", "right", 0, None, "runs", ONE, MANY, 0),
 ("rob", "bottom", 0, "cmd", "top", 0, None, "receives", ONE, MANY, 0),
 ("job", "bottom", 0, "qc", "top", 0, None, "is checked by", ONE, MANY, 0),
 ("ord", "bottom", -130, "ship", "top", 0, None, "is delivered by", ONE, MANY, 1),
 ("ord", "bottom", -100, "rev", "top", 0, None, "is reviewed in", ONE, OPT, 1),
 ("mat", "bottom", 0, "ord", "top", 55, None, "is chosen for", ONE, MANY, 1),
]
# bends chosen by hand so that no two lines cross (y of the horizontal run of a Z route, or x of a vertical run)

rb = E["ord"].y + BH          # bottom of row 2
rt = E["ord"].y               # top of row 2
r1b = E["acc"].y + BH         # bottom of row 1
MID = {
 3: None,
 6: r1b + 14, 17: r1b + 46, 23: r1b + 30,
}
MID[10] = rb + 44; MID[22] = rb + 28; MID[21] = rb + 12; MID[14] = rb + 30
for i, (a, sa, oa, b, sb, ob, mid, verb, ca, cb, li) in enumerate(Rl):
    A, B = E[a], E[b]
    pts = route(A, sa, oa, B, sb, ob, MID.get(i, mid))
    if (sa, sb) == ("top", "top"):                       # Order top -> Job top: up, across, up... handled as U route
        p, q = A.pt(sa, oa), B.pt(sb, ob)
        pts = [p, (p[0], MID[i]), (q[0], MID[i]), q]
    cv.line(pts, color=INK, lw=1.0)
    da = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]); n = math.hypot(*da) or 1
    cv.crow(pts[0], (da[0] / n, da[1] / n), ca)
    db = (pts[-2][0] - pts[-1][0], pts[-2][1] - pts[-1][1]); n = math.hypot(*db) or 1
    cv.crow(pts[-1], (db[0] / n, db[1] / n), cb)
    s0, s1 = pts[min(li, len(pts) - 2)], pts[min(li, len(pts) - 2) + 1]
    mx, my = (s0[0] + s1[0]) / 2, (s0[1] + s1[1]) / 2
    if i == 0: cv.text(mx - 6, my, verb, size=6.9, style="italic", bg="white", ha="right")
    elif i == 1: cv.text(mx + 6, my, verb, size=6.9, style="italic", bg="white", ha="left")
    else: cv.text(mx, my - (8 if abs(s0[1] - s1[1]) < 1 else 0), verb, size=6.9, style="italic", bg="white")

# legend
lx, ly = 40, 850
cv.text(lx, ly - 18, "Legend (crow's foot):", size=7.8, weight="bold", ha="left")
for k, (kind, t) in enumerate([("one_one", "exactly one"), ("zero_one", "zero or one"), ("zero_many", "zero or many")]):
    x = lx + 230 * k + 140
    cv.line([(x - 55, ly), (x, ly)]); cv.crow((x, ly), (-1, 0), kind)
    cv.text(x + 10, ly, t, size=7.5, ha="left")
cv.text(860, 880, "Each line reads in both directions: e.g. one Customer places zero or many Orders; one Order belongs to exactly one Customer.", size=7.6, ha="center")
cv.save(os.path.join(HERE, "03-erd-conceptual.png"))
print("ok")
