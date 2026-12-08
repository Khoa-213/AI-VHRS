"""State-machine renderer with right-angle connectors (matplotlib; PlantUML is not available in the build environment).
nodes: name -> (x, y) centre in units; edges: dict(a, b, label, via, sa, sb, oa, ob, lp)"""
import math
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle, Circle, FancyArrowPatch

BW0, BH = 3.9, 0.6

def render(outfile, nodes, edges, finals=(), start=None, boxes=(), figw=6.3, fs=6.3, pad=0.6, bw=BW0):
    xs0 = [p[0] for p in nodes.values()]
    Wap = (max(xs0) - min(xs0)) + 9.0
    cw = fs * 0.80 / 72 * Wap / figw
    wd = {n: (0.4 if n == '__END__' else max(2.4, len(n) * cw + 0.9)) for n in nodes}
    hh = lambda n: 0.2 if n == '__END__' else BH / 2
    pos = {k: v for k, v in nodes.items()}
    def port(n, side, off=0.0):
        x, y = pos[n]
        return {'t': (x + off, y + hh(n)), 'b': (x + off, y - hh(n)), 'l': (x - wd[n] / 2, y + off), 'r': (x + wd[n] / 2, y + off)}[side]
    xs = [p[0] for p in pos.values()]; ys = [p[1] for p in pos.values()]
    x0, x1 = min(xs) - max(wd.values()) / 2 - pad - 1.4, max(xs) + max(wd.values()) / 2 + pad + 2.2
    y0, y1 = min(ys) - BH / 2 - pad - 0.9, max(ys) + BH / 2 + pad + 0.5
    W, H = x1 - x0, y1 - y0
    fig, ax = plt.subplots(figsize=(figw, figw * H / W))
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.axis('off')
    for (bx0, by0, bx1, by1, title, *al) in boxes:
        ax.add_patch(Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fc='none', ec='#777', lw=0.8, ls=(0, (4, 3)), zorder=0))
        ax.text((bx1 - 0.1) if al else (bx0 + 0.1), by0 + 0.08, title, fontsize=fs - 0.6, va='bottom', ha='right' if al else 'left', color='#444', style='italic')
    for n, (x, y) in pos.items():
        BW = wd[n]
        if n == '__END__':
            ax.add_patch(Circle((x, y), 0.2, fc='white', ec='#222', lw=1.0, zorder=3)); ax.add_patch(Circle((x, y), 0.12, fc='black', zorder=4)); continue
        ax.add_patch(FancyBboxPatch((x - BW / 2, y - BH / 2), BW, BH, boxstyle='round,pad=0,rounding_size=0.14', fc='#f4f4f4', ec='#444', lw=0.9, zorder=3))
        if n in finals:
            if x <= min(xs) + 0.1: fx, fy, sx_, sy_ = x - BW / 2 - 0.95, y, x - BW / 2, y
            else: fx, fy, sx_, sy_ = x, y - BH / 2 - 0.85, x, y - BH / 2
            ax.add_patch(Circle((fx, fy), 0.2, fc='white', ec='#222', lw=1.0, zorder=3)); ax.add_patch(Circle((fx, fy), 0.12, fc='black', zorder=4))
            ex_ = fx + 0.2 if fx < sx_ else fx; ey_ = fy + 0.2 if fy < sy_ else fy
            ax.add_patch(FancyArrowPatch((sx_, sy_), (ex_, ey_), arrowstyle='-|>', mutation_scale=8, lw=0.9, color='#222', shrinkA=0, shrinkB=0, zorder=2))
        ax.text(x, y, n, ha='center', va='center', fontsize=fs, zorder=4)
    if start:
        n, side = start
        sx, sy = port(n, 't')
        ax.add_patch(Circle((sx, sy + 0.55), 0.12, fc='black', zorder=3))
        ax.add_patch(FancyArrowPatch((sx, sy + 0.43), (sx, sy), arrowstyle='-|>', mutation_scale=8, lw=0.9, color='#222', shrinkA=0, shrinkB=0, zorder=2))
    for e in edges:
        a, b = e['a'], e['b']
        sa, sb = e.get('sa', 'b'), e.get('sb', 't')
        p0 = e['pa'] if 'pa' in e else port(a, sa, e.get('oa', 0)); pn = port(b, sb, e.get('ob', 0))
        pts = [p0]; c = p0
        vertical_first = sa in 'bt'
        via = e.get('via', [])
        if not via and sa in 'bt' and sb in 'bt' and abs(p0[0] - pn[0]) > 1e-6:
            via = [('y', (p0[1] + pn[1]) / 2)]
        if not via and sa in 'lr' and sb in 'lr' and abs(p0[1] - pn[1]) > 1e-6:
            via = [('x', (p0[0] + pn[0]) / 2)]
        for k, v in via:
            c = (v, c[1]) if k == 'x' else (c[0], v); pts.append(c)
        if abs(c[0] - pn[0]) > 1e-6 and abs(c[1] - pn[1]) > 1e-6:
            c = (pn[0], c[1]) if sb in 'tb' else (c[0], pn[1]); pts.append(c)
        pts.append(pn)
        for i in range(len(pts) - 2):
            ax.plot([pts[i][0], pts[i + 1][0]], [pts[i][1], pts[i + 1][1]], color='#222', lw=0.9, zorder=2, solid_capstyle='butt')
        ax.add_patch(FancyArrowPatch(pts[-2], pts[-1], arrowstyle='-|>', mutation_scale=8, lw=0.9, color='#222', shrinkA=0, shrinkB=0, zorder=2))
        if e.get('label'):
            lp = e.get('lp')
            if lp is None:
                (xa, ya), (xb, yb) = pts[0], pts[1]
                if abs(xa - xb) < 1e-6: lp = (xa + 0.1, (ya + yb) / 2, 'left')
                else: lp = ((xa + xb) / 2, ya + 0.08, 'center')
            ax.text(lp[0], lp[1], e['label'], fontsize=fs - 0.9, ha=lp[2], va='center' if lp[2] != 'center' else 'bottom', zorder=5,
                    bbox=dict(fc='white', ec='none', pad=0.4))
    fig.savefig(outfile, dpi=220, bbox_inches='tight', pad_inches=0.05)
    plt.close(fig)
