"""Sequence-diagram kit on top of dg.Canvas. Right-angled only: lifelines vertical, messages horizontal.
Items: ("m",a,b,label[,"ret"|"async"]) message; ("self",a,label); ("note",a,b,text);
("alt",label) / ("else",label) / ("end",) combined fragment; ("gap",px)."""
import os
from dg import *

STEP = 30


def seq(path, title, parts, items, mmd_path=None, width=None, col=190, x0=90):
    n = len(parts)
    W = width or (x0 * 2 + col * (n - 1) + 60)
    # first pass: height
    INC = {"m": STEP, "self": STEP + 6, "note": STEP, "alt": 22, "else": 24, "end": 12}
    H = 48 + 34 + 36 + sum((it[1] if it[0] == "gap" else INC[it[0]]) for it in items) + 20 + 30
    cv = Canvas(W, H)
    cv.text(W / 2, 20, title, size=12.5, weight="bold")
    X = {p[0]: x0 + i * col for i, p in enumerate(parts)}
    top = 48
    HEADH = 46
    for key, name, stereo in parts:
        x = X[key]
        w = min(col - 14, 150)
        if "actor" in stereo:
            cv.circle(x, top + 6, 5, fc="white", ec=INK)
            cv.line([(x, top + 11), (x, top + 24)], lw=1.2); cv.line([(x - 9, top + 16), (x + 9, top + 16)], lw=1.2)
            cv.line([(x, top + 24), (x - 7, top + 33)], lw=1.2); cv.line([(x, top + 24), (x + 7, top + 33)], lw=1.2)
            cv.text(x, top + 44, name, size=7.8, weight="bold")
        else:
            cv.rect(x - w / 2, top, w, 34, fc=FILL2)
            cv.text(x, top + 9, stereo, size=6.4, style="italic", color=GREY)
            cv.text(x, top + 23, name, size=7.8, weight="bold")
    ybot = H - 30
    for key, _, stereo in parts:
        cv.line([(X[key], top + (34 if 'actor' not in stereo else 34)), (X[key], ybot)], ls="--", lw=0.7, color="#888888")
    y = top + 34 + 36
    frames = []
    msgs = []
    mm = ["sequenceDiagram"] + ["  participant %s as %s" % (k, nm) for k, nm, _ in parts]
    for it in items:
        t = it[0]
        if t == "gap":
            y += it[1]
        elif t == "m":
            a, b, lab = it[1], it[2], it[3]
            kind = it[4] if len(it) > 4 else ""
            xa, xb = X[a], X[b]
            ls = "--" if kind == "ret" else "-"
            cv.arrow([(xa, y), (xb, y)], kind=("open" if kind in ("ret", "async") else "filled"), ls=ls, lw=1.0)
            msgs.append((a, b, kind, y))
            cv.text((xa + xb) / 2, y - 8, lab, size=6.7, bg="white")
            mm.append("  %s%s%s: %s" % (a, "-->>" if kind == "ret" else ("-)" if kind == "async" else "->>"), b, lab.replace(";", ",")))
            y += STEP
        elif t == "self":
            a, lab = it[1], it[2]
            xa = X[a]
            cv.line([(xa, y - 6), (xa + 34, y - 6), (xa + 34, y + 10)], lw=1.0)
            cv.arrow([(xa + 34, y + 10), (xa, y + 10)], kind="filled", lw=1.0)
            cv.text(xa + 40, y + 2, lab, size=6.7, ha="left", bg="white")
            mm.append("  %s->>%s: %s" % (a, a, lab.replace(";", ",")))
            y += STEP + 6
        elif t == "note":
            a, b, txt = it[1], it[2], it[3]
            xa, xb = X[a], X[b]
            x1, x2 = min(xa, xb) - 40, max(xa, xb) + 40
            cv.rect(x1, y - 10, x2 - x1, 20, fc="#fffbe6", ec="#999999", lw=0.7)
            cv.text((x1 + x2) / 2, y, txt, size=6.6)
            mm.append("  Note over %s,%s: %s" % (a, b, txt.replace(";", ",")))
            y += STEP
        elif t == "alt":
            frames.append((y - 12, it[1]))
            y += 22
            mm.append("  alt %s" % it[1][1])
        elif t == "else":
            d = len(frames) - 1
            cv.line([(x0 - 70 + 10 * d, y - 10), (W - 30 - 10 * d, y - 10)], ls="--", lw=0.8, color="#666666")
            cv.text(x0 - 62 + 10 * d, y - 3, "[%s]" % it[1], size=6.6, ha="left", bg="white")
            mm.append("  else %s" % it[1])
            y += 24
        elif t == "end":
            d = len(frames) - 1
            y0, lab = frames.pop()
            xl, xr = x0 - 70 + 10 * d, W - 30 - 10 * d
            cv.rect(xl, y0, xr - xl, y - y0 - 6, fc="none", ec="#666666", lw=0.9)
            cv.rect(xl, y0, 34, 15, fc="white", ec="#666666", lw=0.9)
            cv.text(xl + 17, y0 + 8, lab[0], size=6.8, weight="bold")
            cv.text(xl + 40, y0 + 8, "[%s]" % lab[1], size=6.6, ha="left")
            mm.append("  end")
            y += 12
    for i, (a, b, kind, y0) in enumerate(msgs):
        if kind == "ret":
            continue
        y1 = None
        for (a2, b2, k2, y2) in msgs[i + 1:i + 3]:
            if k2 == "ret" and a2 == b:
                y1 = y2; break
        if y1 is None: y1 = y0 + 14
        cv.rect(X[b] - 4, y0 - 2, 8, y1 - y0 + 4, fc="white", ec="#555555", lw=0.8, z=1.2)
    cv.save(path)
    if mmd_path:
        open(mmd_path, "w").write("\n".join(mm))
