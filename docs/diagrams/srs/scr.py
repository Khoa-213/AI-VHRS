"""Screen-flow renderer with right-angle connectors (matplotlib; no curved edges).
nodes: key -> dict(x, y, text, dialog=False); edges: dict(a, b, label, sa, sb, oa, ob, via, lp)
entries: (text, target, side) -> filled start circle with a label; clusters: (x0, y0, x1, y1, title)."""
import textwrap
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle, Circle, FancyArrowPatch

NW = 3.4


def render(outfile, nodes, edges, entries=(), clusters=(), figw=6.3, wrap=15, lab_scale=0.86):
    wrapped = {}
    for k, v in nodes.items():
        code, _, name = v['text'].partition(' ')
        wrapped[k] = [code] + textwrap.wrap(name, wrap) + (['<<dialog>>'] if v.get('dialog') else [])
    xs = [v['x'] for v in nodes.values()]; ys = [v['y'] for v in nodes.values()]
    sidex = {'l': -0.9, 'r': 0.9, 't': 0.0, 'b': 0.0}
    allx = xs + [nodes[t]['x'] + sidex[sd] for _, t, sd in entries] + [c[0] for c in clusters] + [c[2] for c in clusters]
    x0, x1 = min(allx) - NW / 2 - 0.5 - (3.0 if any(e[2] == 'l' for e in entries) else 0), max(allx) + NW / 2 + 0.5 + 2.8
    W = x1 - x0
    maxc = max(len(l) for v in wrapped.values() for l in v)
    fs = min(8.0, 0.84 * NW * (figw / W) * 72 / (0.58 * maxc))
    lh = fs * 1.2 / 72 * W / figw
    info = {k: (v, 0.5 + lh * len(v)) for k, v in wrapped.items()}
    def port(n, side, off=0.0):
        v = nodes[n]; x, y = v['x'], v['y']; h = info[n][1]
        return {'t': (x + off, y + h / 2), 'b': (x + off, y - h / 2), 'l': (x - NW / 2, y + off), 'r': (x + NW / 2, y + off)}[side]
    ex = []
    for t, tgt, side in entries:
        px, py = port(tgt, side)
        cx, cy = {'t': (px, py + 0.9), 'b': (px, py - 0.9), 'l': (px - 0.9, py), 'r': (px + 0.9, py)}[side]
        ex.append((t, tgt, side, (px, py), (cx, cy)))
    ally = ys + [e[4][1] for e in ex] + [c[1] for c in clusters] + [c[3] for c in clusters]
    y0, y1 = min(ally) - 1.1, max(ally) + 1.1
    H = y1 - y0
    fig, ax = plt.subplots(figsize=(figw, figw * H / W))
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.axis('off')
    for (cx0, cy0, cx1, cy1, title) in clusters:
        ax.add_patch(Rectangle((cx0, cy0), cx1 - cx0, cy1 - cy0, fc='#fbfbfb', ec='#888', lw=0.8, zorder=0))
        ax.text(cx0 + 0.15, cy1 - 0.12, title, fontsize=fs + 0.6, va='top', ha='left', color='#333', fontweight='bold')
    for k, v in nodes.items():
        x, y = v['x'], v['y']; lines, h = info[k]
        ax.add_patch(FancyBboxPatch((x - NW / 2, y - h / 2), NW, h, boxstyle='round,pad=0,rounding_size=0.14',
                                    fc='white' if v.get('dialog') else '#f4f4f4', ec='#444', lw=0.9, zorder=3))
        ax.text(x, y, '\n'.join(lines), ha='center', va='center', fontsize=fs, linespacing=1.2, zorder=4)
    for t, tgt, side, p, c in ex:
        ax.add_patch(Circle(c, 0.16, fc='black', zorder=3))
        sh = {'t': (c[0], c[1] - 0.16), 'b': (c[0], c[1] + 0.16), 'l': (c[0] + 0.16, c[1]), 'r': (c[0] - 0.16, c[1])}[side]
        ax.add_patch(FancyArrowPatch(sh, p, arrowstyle='-|>', mutation_scale=8, lw=0.9, color='#222', shrinkA=0, shrinkB=0, zorder=2))
        if side in 'tb': ax.text(c[0] + 0.25, c[1], t, fontsize=fs * lab_scale, ha='left', va='center')
        elif side == 'l': ax.text(c[0] - 0.25, c[1], t, fontsize=fs * lab_scale, ha='right', va='center')
        else: ax.text(c[0] + 0.25, c[1], t, fontsize=fs * lab_scale, ha='left', va='center')
    for e in edges:
        a, b = e['a'], e['b']; sa, sb = e.get('sa', 'b'), e.get('sb', 't')
        p0 = port(a, sa, e.get('oa', 0)); pn = port(b, sb, e.get('ob', 0))
        pts = [p0]; c = p0
        via = e.get('via', [])
        if not via and sa in 'bt' and sb in 'bt' and abs(p0[0] - pn[0]) > 1e-6: via = [('y', (p0[1] + pn[1]) / 2)]
        if not via and sa in 'lr' and sb in 'lr' and abs(p0[1] - pn[1]) > 1e-6: via = [('x', (p0[0] + pn[0]) / 2)]
        for kk, vv in via:
            c = (vv, c[1]) if kk == 'x' else (c[0], vv); pts.append(c)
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
                lp = (xa + 0.12, (ya + yb) / 2, 'left') if abs(xa - xb) < 1e-6 else ((xa + xb) / 2, ya + 0.08, 'center')
            ax.text(lp[0], lp[1], e['label'], fontsize=fs * lab_scale, ha=lp[2], va='center' if lp[2] != 'center' else 'bottom', zorder=5,
                    bbox=dict(fc='white', ec='none', pad=0.4))
    fig.savefig(outfile, dpi=220, bbox_inches='tight', pad_inches=0.05)
    plt.close(fig)
