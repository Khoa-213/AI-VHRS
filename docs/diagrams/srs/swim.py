"""Tiny swimlane renderer used by the activity diagrams (PlantUML is not available in the build environment).
Rows are spaced from the real node heights so that boxes never touch diamonds."""
import textwrap, math, re
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon, Circle, Rectangle, FancyArrowPatch

LW = 2.45   # lane width (units)
GAP = 0.32 # free space between two rows

def clean(t):
    return t.strip()
    t = re.sub(r'\s*\((?:BR|WF|NFR)-\d+(?:[ ,]+(?:BR|WF|NFR)-\d+)*\)', '', t)
    return re.sub(r'\s*\b(?:BR|NFR)-\d+\b', '', t).strip()

def render(outfile, lanes, nodes, edges, rows=None, figw=None, rowh=None, wrap=None, fs=5.8):
    """nodes: id -> (kind, lane, dx, row, text) ; kinds: start end action decision merge bar
       edges: (a, b, label[, waypoints[(lane, dx, row)]])"""
    figw = figw or min(6.3, 1.45 * len(lanes))
    W = len(lanes) * LW
    upu = figw / W
    lh = fs * 1.5 / 72 / upu
    cw = fs * 0.68 / 72 / upu
    # ---- sizes
    size = {}
    for nid, (kind, lane, dx, row, text) in nodes.items():
        text = clean(text)
        if kind == 'start': size[nid] = (0.26, 0.26, '')
        elif kind == 'end':
            t = textwrap.fill(text, 18) if text else ''
            size[nid] = (0.34, 0.34 + (0.2 + lh * (t.count('\n') + 1) if t else 0), t)
        elif kind == 'action':
            w = 1.85; t = textwrap.fill(text, int((w - 0.2) / cw)); size[nid] = (w, 0.26 + lh * (t.count('\n') + 1), t)
        elif kind == 'decision':
            t = textwrap.fill(text, max(10, int(1.25 / cw)))
            size[nid] = (0.8, 0.6 + lh * (t.count('\n') + 1) * 1.15, t)
        elif kind == 'merge': size[nid] = (0.34, 0.34, '')
        else: size[nid] = (1.8, 0.08, '')
    # ---- rows
    keys = sorted({n[3] for n in nodes.values()})
    half = {k: max(size[i][1] for i, n in nodes.items() if n[3] == k) / 2 for k in keys}
    ys = {}; y = -0.55 - half[keys[0]]
    for j, k in enumerate(keys):
        if j: y -= half[keys[j - 1]] + GAP + half[k]
        ys[k] = y
    H = -y + half[keys[-1]] + 0.9
    def py(row):
        if row in ys: return ys[row]
        lo = max([k for k in keys if k < row], default=keys[0]); hi = min([k for k in keys if k > row], default=keys[-1])
        return ys[lo] if lo == hi else ys[lo] + (ys[hi] - ys[lo]) * (row - lo) / (hi - lo)
    def px(lane, dx): return lane * LW + LW / 2 + dx
    fig, ax = plt.subplots(figsize=(figw, figw * H / W))
    ax.set_xlim(0, W); ax.set_ylim(-H + 0.6, 0.6); ax.axis('off')
    for i, name in enumerate(lanes):
        ax.add_patch(Rectangle((i * LW, -H + 0.6), LW, H, fc='none', ec='#555', lw=0.8))
        ax.add_patch(Rectangle((i * LW, 0.0), LW, 0.6, fc='#e8e8e8', ec='#555', lw=0.8))
        ax.text(i * LW + LW / 2, 0.3, name, ha='center', va='center', fontsize=fs + 1, fontweight='bold')
    pos, shape = {}, {}
    for nid, (kind, lane, dx, row, text) in nodes.items():
        x, yy = px(lane, dx), py(row); pos[nid] = (x, yy); w, h, t = size[nid]
        if kind == 'start':
            ax.add_patch(Circle((x, yy), 0.13, fc='black', ec='black', zorder=3)); shape[nid] = ('c', 0.13, 0.13)
        elif kind == 'end':
            ax.add_patch(Circle((x, yy), 0.17, fc='white', ec='black', lw=1, zorder=3)); ax.add_patch(Circle((x, yy), 0.10, fc='black', zorder=4)); shape[nid] = ('c', 0.17, 0.17)
            if t: ax.text(x, yy - 0.26, t, ha='center', va='top', fontsize=fs - 0.4, zorder=5)
        elif kind == 'action':
            ax.add_patch(FancyBboxPatch((x - w / 2, yy - h / 2), w, h, boxstyle='round,pad=0,rounding_size=0.12', fc='#f4f4f4', ec='#444', lw=0.9, zorder=3))
            ax.text(x, yy, t, ha='center', va='center', fontsize=fs, linespacing=1.15, zorder=4); shape[nid] = ('r', w / 2, h / 2)
        elif kind == 'decision':
            dh = 0.6; yc = yy
            ax.add_patch(Polygon([(x, yc + dh / 2), (x + w / 2, yc), (x, yc - dh / 2), (x - w / 2, yc)], fc='white', ec='#444', lw=0.9, zorder=3))
            ax.text(x + 0.12, yc + dh / 2 + 0.03, t, ha='left', va='bottom', fontsize=fs - 0.3, linespacing=1.1, zorder=4); shape[nid] = ('d', w / 2, dh / 2)
        elif kind == 'merge':
            hh = 0.17
            ax.add_patch(Polygon([(x, yy + hh), (x + hh, yy), (x, yy - hh), (x - hh, yy)], fc='white', ec='#444', lw=0.9, zorder=3)); shape[nid] = ('d', hh, hh)
        elif kind == 'bar':
            ax.add_patch(Rectangle((x - 0.9, yy - 0.04), 1.8, 0.08, fc='black', zorder=3)); shape[nid] = ('r', 0.9, 0.04)
    def clip(nid, frm):
        """point on the border of node nid, on the segment from its centre towards `frm`."""
        cx, cy = pos[nid]; k, a, b = shape[nid]
        dx, dy = frm[0] - cx, frm[1] - cy
        if dx == 0 and dy == 0: return cx, cy
        lo, hi = 0.0, 1.0
        def inside(t):
            u, v = dx * t, dy * t
            if k == 'c': return u * u + v * v <= a * a
            if k == 'r': return abs(u) <= a and abs(v) <= b
            return abs(u) / a + abs(v) / b <= 1
        # largest t still inside
        for _ in range(40):
            mid = (lo + hi) / 2
            if inside(mid): lo = mid
            else: hi = mid
        return cx + dx * lo, cy + dy * lo
    for e in edges:
        a, b, label = e[0], e[1], e[2]
        way = e[3] if len(e) > 3 else None
        if way is None:
            (ax_, ay_), (bx_, by_) = pos[a], pos[b]
            if abs(ax_ - bx_) < 0.01: pts = []
            else:
                ym = (by_ + shape[b][2] + 0.2) if by_ < ay_ else ay_
                pts = [(ax_, ym), (bx_, ym)] if by_ < ay_ else [(bx_, ay_)]
        else:
            pts = [(px(l, d), py(r)) for (l, d, r) in way]
        path = [pos[a]] + pts + [pos[b]]
        p0 = clip(a, path[1]); p1 = clip(b, path[-2])
        path = [p0] + path[1:-1] + [p1]
        for i in range(len(path) - 2):
            ax.plot([path[i][0], path[i + 1][0]], [path[i][1], path[i + 1][1]], color='#222', lw=0.9, zorder=2)
        ax.add_patch(FancyArrowPatch(path[-2], path[-1], arrowstyle='-|>', mutation_scale=8, lw=0.9, color='#222', zorder=2, shrinkA=0, shrinkB=0))
        if label:
            # label next to the first segment
            (x0, y0), (x1, y1) = path[0], path[1]
            L = math.hypot(x1 - x0, y1 - y0) or 1; ux, uy = (x1 - x0) / L, (y1 - y0) / L
            d = min(0.12, L / 3)
            if abs(ux) > abs(uy):   # horizontal: above the line, near the start
                ax.text(x0 + ux * 0.1, y0 + 0.04, label, ha='left' if ux > 0 else 'right', va='bottom', fontsize=fs - 0.8, zorder=5)
            else:                   # vertical: right of the line, near the start
                ax.text(x0 + 0.2, y0 + (0.02 if uy < 0 else 0.15), label, ha='left', va='center', fontsize=fs - 0.8, zorder=5, bbox=dict(fc='white', ec='none', pad=0.3))
    fig.savefig(outfile, dpi=220, bbox_inches='tight', pad_inches=0.05)
    plt.close(fig)
