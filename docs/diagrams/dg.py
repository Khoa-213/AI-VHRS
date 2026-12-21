"""dg.py - small drawing kit shared by the Report 4 diagram scripts (matplotlib only).
Coordinates are in 'units' (1 unit = 0.01 inch at figure size; y grows downward). Lines are always horizontal or vertical."""
import math
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Rectangle, Circle

INK = "#222222"
GREY = "#777777"
FILL = "#f4f4f4"
FILL2 = "#e6e6e6"
FONT = "DejaVu Sans"


class Canvas:
    def __init__(self, w, h, dpi=200):
        self.w, self.h, self.dpi = w, h, dpi
        self.fig = plt.figure(figsize=(w / 100, h / 100), dpi=dpi)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, w)
        self.ax.set_ylim(h, 0)
        self.ax.axis("off")
        self._r = self.fig.canvas.get_renderer()

    # ---- text -------------------------------------------------------------------------------------------------
    def measure(self, s, size=9, weight="normal", style="normal", family=FONT):
        t = self.ax.text(0, 0, s, fontsize=size, fontweight=weight, fontstyle=style, family=family)
        bb = t.get_window_extent(self._r)
        t.remove()
        k = 100.0 / self.dpi
        return bb.width * k, bb.height * k

    def text(self, x, y, s, size=9, weight="normal", ha="center", va="center", color=INK, style="normal", family=FONT,
             bg=None, rot=0, ls=1.25, z=6):
        kw = {}
        if bg:
            kw["bbox"] = dict(fc=bg, ec="none", pad=1.2)
        return self.ax.text(x, y, s, fontsize=size, fontweight=weight, ha=ha, va=va, color=color, fontstyle=style,
                            family=family, rotation=rot, linespacing=ls, zorder=z, **kw)

    # ---- shapes -----------------------------------------------------------------------------------------------
    def rect(self, x, y, w, h, fc=FILL, ec=GREY, lw=1.0, ls="-", z=2):
        self.ax.add_patch(Rectangle((x, y), w, h, fc=fc, ec=ec, lw=lw, ls=ls, zorder=z))

    def poly(self, pts, fc=FILL, ec=GREY, lw=1.0, z=2):
        self.ax.add_patch(Polygon(pts, closed=True, fc=fc, ec=ec, lw=lw, zorder=z))

    def circle(self, x, y, r, fc="white", ec=INK, lw=1.0, z=4):
        self.ax.add_patch(Circle((x, y), r, fc=fc, ec=ec, lw=lw, zorder=z))

    def line(self, pts, lw=1.0, ls="-", color=INK, z=3):
        xs, ys = zip(*pts)
        self.ax.plot(xs, ys, color=color, lw=lw, ls=ls, zorder=z, solid_capstyle="butt")

    # ---- arrow heads (at pts[-1], direction from pts[-2]) -----------------------------------------------------
    def head(self, p, q, kind="open", size=7, lw=1.0, color=INK):
        """p = tip, q = previous point on the line. kinds: open, filled, hollow, diamond_h, diamond_f"""
        dx, dy = p[0] - q[0], p[1] - q[1]
        n = math.hypot(dx, dy) or 1
        ux, uy = dx / n, dy / n
        px, py = -uy, ux
        if kind in ("open", "filled", "hollow"):
            b = (p[0] - ux * size * 1.5, p[1] - uy * size * 1.5)
            a1 = (b[0] + px * size * 0.6, b[1] + py * size * 0.6)
            a2 = (b[0] - px * size * 0.6, b[1] - py * size * 0.6)
            if kind == "open":
                self.line([a1, p, a2], lw=lw, color=color)
            else:
                self.poly([p, a1, a2], fc=(color if kind == "filled" else "white"), ec=color, lw=lw, z=4)
        else:
            m = (p[0] - ux * size * 1.6, p[1] - uy * size * 1.6)
            b = (p[0] - ux * size * 3.2, p[1] - uy * size * 3.2)
            a1 = (m[0] + px * size * 0.7, m[1] + py * size * 0.7)
            a2 = (m[0] - px * size * 0.7, m[1] - py * size * 0.7)
            self.poly([p, a1, b, a2], fc=(color if kind == "diamond_f" else "white"), ec=color, lw=lw, z=4)

    def arrow(self, pts, kind="open", ls="-", lw=1.0, color=INK, size=7, start=None):
        pts = list(pts)
        self.line(pts, lw=lw, ls=ls, color=color)
        self.head(pts[-1], pts[-2], kind, size=size, lw=lw, color=color)
        if start:
            self.head(pts[0], pts[1], start, size=size, lw=lw, color=color)

    # ---- crow's foot ------------------------------------------------------------------------------------------
    def crow(self, p, d, kind, lw=1.0):
        """p = point on the box edge, d = unit vector pointing away from the box along the line.
        kind: one | many | zero_one | zero_many | one_one | one_many"""
        ux, uy = d
        px, py = -uy, ux
        at = lambda t, s=0: (p[0] + ux * t + px * s, p[1] + uy * t + py * s)
        def bar(t):
            self.line([at(t, -5), at(t, 5)], lw=lw)
        def foot():
            self.line([at(11, 0), at(0, -5.5)], lw=lw)
            self.line([at(11, 0), at(0, 5.5)], lw=lw)
            self.line([at(11, 0), at(0, 0)], lw=lw)
        def zero(t):
            self.circle(*at(t), 3.6, lw=lw)
        if kind == "one":
            bar(8)
        elif kind == "one_one":
            bar(7); bar(12)
        elif kind == "zero_one":
            bar(7); zero(14.5)
        elif kind == "many":
            foot()
        elif kind == "one_many":
            foot(); bar(15)
        elif kind == "zero_many":
            foot(); zero(15.5)

    def save(self, path):
        self.fig.savefig(path, dpi=self.dpi, facecolor="white")
        plt.close(self.fig)


def wrap(s, n):
    import textwrap
    return "\n".join(textwrap.wrap(s, n))


# ---- boxes and orthogonal routing (used by the ERD scripts) ---------------------------------------------------------
class Box:
    def __init__(self, name, x, y, w, h):
        self.name, self.x, self.y, self.w, self.h = name, x, y, w, h

    @property
    def cx(self): return self.x + self.w / 2
    @property
    def cy(self): return self.y + self.h / 2

    def pt(self, side, off=0):
        if side == "top": return (self.cx + off, self.y)
        if side == "bottom": return (self.cx + off, self.y + self.h)
        if side == "left": return (self.x, self.cy + off)
        return (self.x + self.w, self.cy + off)


DIRS = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}


def route(a, sa, oa, b, sb, ob, mid=None):
    """Orthogonal polyline from box a (side sa, offset oa) to box b (side sb, offset ob)."""
    p, q = a.pt(sa, oa), b.pt(sb, ob)
    vert = lambda s: s in ("top", "bottom")
    if vert(sa) and vert(sb):                       # Z (or straight) route
        if abs(p[0] - q[0]) < 0.5: return [p, q]
        ym = mid if mid is not None else (p[1] + q[1]) / 2
        return [p, (p[0], ym), (q[0], ym), q]
    if not vert(sa) and not vert(sb):
        if abs(p[1] - q[1]) < 0.5: return [p, q]
        xm = mid if mid is not None else (p[0] + q[0]) / 2
        return [p, (xm, p[1]), (xm, q[1]), q]
    if vert(sa):                                    # vertical out of a, horizontal into b
        return [p, (p[0], q[1]), q]
    return [p, (q[0], p[1]), q]                     # horizontal out of a, vertical into b


def end_dir(a, sa):
    return DIRS[sa]
