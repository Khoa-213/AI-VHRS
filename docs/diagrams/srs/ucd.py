"""Tiny UML use case diagram renderer (PlantUML is not available in the build environment)."""
import math, textwrap
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse, Rectangle, Circle, FancyArrowPatch

def figure(actors, ucs, assoc, rels, ncols, nrows, title, outfile, figw=6.3, fs=6.6):
    """actors: name -> (side 'L'|'R', row, stereotype or '')   ucs: id -> (col, row, label)
       assoc: [(actor, uc)]  rels: [(from_uc, to_uc, 'include'|'extend')]"""
    CW, RH = 3.8, 0.93          # column width, row height (units)
    left, right = 2.3, 2.3     # actor margins
    W = left + ncols * CW + right
    H = nrows * RH + 1.2
    fig, ax = plt.subplots(figsize=(figw, figw * H / W))
    ax.set_xlim(0, W); ax.set_ylim(-H + 0.2, 0.2); ax.axis('off')
    bx0, bx1 = left - 0.15, left + ncols * CW + 0.15
    ax.add_patch(Rectangle((bx0, -H + 0.45), bx1 - bx0, H - 0.5, fc='none', ec='#444', lw=1))
    ax.text((bx0 + bx1) / 2, -0.38, title, ha='center', va='center', fontsize=fs + 1, fontweight='bold')
    pos = {}
    for uid, (c, r, label) in ucs.items():
        x = left + CW * (c + 0.5); y = -0.9 - r * RH
        pos[uid] = (x, y)
        ax.add_patch(Ellipse((x, y), 2.7, 0.84, fc='#f4f4f4', ec='#444', lw=0.9, zorder=3))
        ax.text(x, y, uid + '\n' + textwrap.fill(label, 21), ha='center', va='center', fontsize=fs, linespacing=1.1, zorder=4)
    apos = {}
    for name, (side, r, st) in actors.items():
        x = 1.05 if side == 'L' else W - 1.05
        y = -0.9 - r * RH
        apos[name] = (x, y)
        ax.add_patch(Circle((x, y + 0.42), 0.14, fc='white', ec='#222', lw=1))
        ax.plot([x, x], [y + 0.28, y - 0.05], color='#222', lw=1)
        ax.plot([x - 0.22, x + 0.22], [y + 0.18, y + 0.18], color='#222', lw=1)
        ax.plot([x, x - 0.18], [y - 0.05, y - 0.3], color='#222', lw=1); ax.plot([x, x + 0.18], [y - 0.05, y - 0.3], color='#222', lw=1)
        t = (('<<' + st + '>>\n') if st else '') + textwrap.fill(name, 14)
        ax.text(x, y - 0.38, t, ha='center', va='top', fontsize=fs, linespacing=1.1)
    def edge_pt(uid, toward):
        cx, cy = pos[uid]; dx, dy = toward[0] - cx, toward[1] - cy
        a, b = 1.35, 0.42
        k = 1 / math.sqrt((dx / a) ** 2 + (dy / b) ** 2) if (dx or dy) else 0
        return cx + dx * k, cy + dy * k
    from collections import defaultdict
    by = defaultdict(list)
    for an, uid in assoc: by[an].append(uid)
    for an, uids in by.items():
        axp, ayp = apos[an]
        if actors[an][0] == 'L' and len(uids) >= 3:
            xt = left + 0.1 - 0.0
            ys = [pos[u][1] for u in uids] + [ayp + 0.1]
            xl = min(pos[u][0] for u in uids) - 1.35
            xt = xl - 0.35
            ax.plot([xt, xt], [min(ys), max(ys)], color='#444', lw=0.7, zorder=2)
            ax.plot([axp + 0.25, xt], [ayp + 0.1, ayp + 0.1], color='#444', lw=0.7, zorder=2)
            for u in uids:
                ax.plot([xt, pos[u][0] - 1.35], [pos[u][1], pos[u][1]], color='#444', lw=0.7, zorder=2)
        else:
            for uid in uids:
                p = edge_pt(uid, (axp, ayp + 0.1))
                ax.plot([axp + (0.22 if axp < W / 2 else -0.22), p[0]], [ayp + 0.1, p[1]], color='#444', lw=0.7, zorder=2)
    for a, b, kind in rels:
        pa, pb = edge_pt(a, pos[b]), edge_pt(b, pos[a])
        ax.add_patch(FancyArrowPatch(pa, pb, arrowstyle='->', mutation_scale=8, lw=0.8, color='#333', linestyle=(0, (4, 3)), zorder=2, shrinkA=0, shrinkB=0))
        mx, my = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
        ax.text(mx, my + 0.13, '<<' + kind + '>>', fontsize=fs - 1, ha='center', va='bottom', zorder=5)
    fig.savefig(outfile, dpi=220, bbox_inches='tight', pad_inches=0.05); plt.close(fig)
