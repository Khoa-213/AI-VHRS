#!/usr/bin/env python3
"""Figure 2 - UML component diagram of AI-VHRS (Report 4, section 1.1). Run: python3 01-component.py
Also writes 01-component.puml, a PlantUML text mirror generated from the same data (not rendered by this build)."""
import math, os
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1340, 1040
cv = Canvas(W, H)
cv.text(W / 2, 20, "Component diagram - AI-VHRS", size=14, weight="bold")

PUML = ["@startuml", "skinparam componentStyle uml2", "skinparam linetype ortho", "left to right direction"]


def comp(x, y, w, h, name, tech="", stereo="«component»", fc=FILL, bold=True, size=10, dashed=False, cx=None):
    cx = x + w / 2 if cx is None else cx
    cv.rect(x, y, w, h, fc=fc, ec=GREY, ls="--" if dashed else "-")
    # component icon, top right
    ix, iy = x + w - 22, y + 6
    cv.rect(ix, iy, 14, 10, fc="white", ec=GREY, lw=0.8, z=4)
    cv.rect(ix - 4, iy + 2, 8, 2.6, fc="white", ec=GREY, lw=0.8, z=5)
    cv.rect(ix - 4, iy + 5.6, 8, 2.6, fc="white", ec=GREY, lw=0.8, z=5)
    cv.text(cx - 6, y + 11, stereo, size=7, style="italic", color=GREY)
    cv.text(cx, y + 25, name, size=size, weight="bold" if bold else "normal")
    if tech:
        cv.text(cx, y + 38, tech, size=7.5, color="#444444", va="top")


def node_ext(x, y, w, h, name, tech=""):
    cv.rect(x, y, w, h, fc="white", ec=INK, lw=1.0)
    cv.text(x + w / 2, y + h * (0.36 if tech else 0.5), name, size=8.8, weight="bold")
    if tech:
        cv.text(x + w / 2, y + h * 0.72, tech, size=7.3, color="#444444")


def ball(x, y, d):          # provided interface at the box edge point (x, y); d = unit vector pointing away from the box
    ex, ey = x + d[0] * 9, y + d[1] * 9
    cv.line([(x, y), (ex, ey)])
    cx, cy = x + d[0] * 14, y + d[1] * 14
    cv.circle(cx, cy, 5)


def socket(x, y, d):        # required interface at the box edge point (x, y); the arc opens along d
    cx, cy = x + d[0] * 6, y + d[1] * 6
    base = math.atan2(-d[1], d[0])
    pts = [(cx + 6.5 * math.cos(base + t), cy - 6.5 * math.sin(base + t)) for t in [i * math.pi / 24 - math.pi / 2 for i in range(25)]]
    cv.line(pts)
    cv.line([(x, y), (cx - d[0] * 0, cy)]) if False else None


def link(pts, label="", lpos=None, align="center", provider=True, tag="", ls="-", both=False):
    """Orthogonal assembly connector: socket at the consumer end (pts[0]), ball at the provider end (pts[-1])."""
    pts = list(pts)
    d0 = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]); n0 = math.hypot(*d0); d0 = (d0[0] / n0, d0[1] / n0)
    d1 = (pts[-2][0] - pts[-1][0], pts[-2][1] - pts[-1][1]); n1 = math.hypot(*d1); d1 = (d1[0] / n1, d1[1] / n1)
    s = (pts[0][0] + d0[0] * 12, pts[0][1] + d0[1] * 12)
    e = (pts[-1][0] + d1[0] * 19, pts[-1][1] + d1[1] * 19)
    cv.line([s] + pts[1:-1] + [e], ls=ls)
    socket(pts[0][0], pts[0][1], d0)
    ball(pts[-1][0], pts[-1][1], d1)
    if label and lpos:
        cv.text(lpos[0], lpos[1], label, size=7.4, ha=align, bg="white", ls=1.15)


# ---- actors ---------------------------------------------------------------------------------------------------------
def actor(x, y, w, text):
    cv.rect(x, y, w, 30, fc="white", ec=GREY, lw=0.9)
    cv.text(x + w / 2, y + 15, text, size=8, ls=1.15)
    cv.text(x + w / 2, y - 8, "«actor»", size=7, style="italic", color=GREY)


actor(40, 42, 260, "Customer, Staff, Manager, Admin")
actor(340, 42, 260, "Technical Staff")
cv.line([(170, 72), (170, 104)]); cv.text(176, 88, "browser", size=7.2, ha="left")
cv.line([(470, 72), (470, 104)]); cv.text(476, 88, "uses", size=7.2, ha="left")

# ---- system boundary ------------------------------------------------------------------------------------------------
BX0, BY0, BX1, BY1 = 20, 92, 975, 925
cv.rect(BX0, BY0, BX1 - BX0, BY1 - BY0, fc="white", ec=INK, lw=1.2, z=1)
cv.text(BX1 - 8, BY0 + 10, "«system»  AI-VHRS", size=8.5, ha="right", style="italic", color=GREY)

# ---- client tier ----------------------------------------------------------------------------------------------------
comp(40, 104, 260, 66, "Web Application", "React 19 + Vite, TypeScript (Vercel)")
comp(340, 104, 260, 66, "Desktop Application", "Flutter / Dart, Riverpod (Windows)")
comp(640, 104, 260, 66, "Robot Agent", "Python 3.11, Fairino SDK, PyBullet")

# ---- backend --------------------------------------------------------------------------------------------------------
comp(40, 222, 870, 478, "Backend API", "FastAPI, Python 3.11, one uvicorn worker\nDocker on Render (Singapore)", fc="#fafafa", bold=True, size=11, cx=320)
comp(60, 292, 830, 56, "REST API layer", "api/v1 routers, 35 modules; JWT authentication, role checks, rate limit, SSE stream", fc=FILL2, size=9.5)
comp(60, 372, 200, 76, "Background jobs", "asyncio loop in the same process\n(expiry, auto-accept, purge)", fc=FILL2, size=9.5)
comp(290, 372, 340, 76, "Services", "orders, quotations, payments, sketches, scheduling,\nrobot_link, production_snapshot, eta, shipments ...", fc=FILL2, size=9.5)
comp(660, 372, 210, 76, "Domain rules", "pure functions: quotation, payment,\nrefund, eta, job, delivery rules", fc=FILL2, size=9.5)
comp(60, 500, 330, 76, "Repositories", "SQLAlchemy 2 sessions and queries; models", fc=FILL2, size=9.5)
comp(410, 500, 220, 76, "AI engines", "stroke_ai (OpenCV, numpy), ai/htr, ai/assistant", fc=FILL2, size=9.5)
comp(650, 500, 220, 180, "Integration adapters", "payOS / VNPay / MoMo / mock,\nGHN / mock, SMTP, SMS,\nGoogle and Firebase token checks,\nSupabase Storage client", fc=FILL2, size=9.5)

# dependencies inside the backend (UML dependency: dashed open arrow)
cv.arrow([(460, 348), (460, 372)], ls="--", lw=0.9); cv.text(466, 361, "uses", size=7, ha="left")
cv.arrow([(260, 410), (290, 410)], ls="--", lw=0.9)
cv.arrow([(630, 410), (660, 410)], ls="--", lw=0.9)
cv.arrow([(340, 448), (340, 500)], ls="--", lw=0.9)
cv.arrow([(520, 448), (520, 500)], ls="--", lw=0.9)
cv.arrow([(600, 448), (600, 474), (700, 474), (700, 500)], ls="--", lw=0.9)

# ---- data tier ------------------------------------------------------------------------------------------------------
comp(60, 770, 330, 96, "PostgreSQL (Supabase)", "56 tables, 43 Alembic migrations, triggers guard the order and\nproduction states; table robot_commands is the command queue\n(no message broker)", stereo="«database»", fc=FILL)
comp(640, 770, 260, 96, "Object storage", "Supabase Storage, bucket order-inputs\n(original images, sketches, PDFs, photos)", stereo="«storage»", fc=FILL)

# ---- external systems -----------------------------------------------------------------------------------------------
EX = 1100
cv.text(EX + 100, 60, "External systems", size=9, weight="bold")
ext = [("Fairino FR3 robot", "arm, Fairino SDK on TCP/IP", 150),
       ("ESP32 gripper", "serial line (USB)", 195)]
node_ext(EX, 128, 210, 40, "Fairino FR3 robot", "Fairino SDK over TCP/IP")
node_ext(EX, 190, 210, 40, "ESP32 gripper controller", "serial line")
node_ext(EX, 330, 210, 44, "Payment gateways", "payOS, VNPay, MoMo")
node_ext(EX, 400, 210, 44, "GHN carrier", "shipping fee, waybill, tracking")
node_ext(EX, 470, 210, 44, "SMTP mail server", "notification and reset mail")
node_ext(EX, 540, 210, 44, "SMS provider", "SpeedSMS (mock by default)")
node_ext(EX, 610, 210, 44, "Google and Firebase", "ID token check, phone proof")
node_ext(EX, 868, 210, 44, "LLM providers", "Gemini, Anthropic, OpenAI")

# ---- connectors -----------------------------------------------------------------------------------------------------
# clients -> REST API (sockets at the clients, ball at the API)
link([(170, 170), (170, 292)], "HTTPS, REST/JSON\nsync", (170, 205), "center")
link([(470, 170), (470, 292)], "HTTPS, REST/JSON\nsync", (470, 205), "center")
link([(770, 170), (770, 292)], "HTTPS, POST /agent/sync\nevery 1 s, sync", (770, 205), "center")
cv.text(182, 272, "I-1", size=7.2, ha="left", color=GREY); cv.text(482, 272, "I-1", size=7.2, ha="left", color=GREY); cv.text(782, 272, "I-2", size=7.2, ha="left", color=GREY)

# robot agent -> hardware
link([(900, 140), (1100, 140)], "Fairino SDK,\nTCP/IP, sync", (1040, 117), "center")
link([(900, 198), (1100, 198)], "serial,\nsync", (1040, 178), "center")

# data tier
link([(225, 576), (225, 770)], "SQL over TLS\n(psycopg), sync", (225, 665), "center")
link([(770, 680), (770, 770)], "HTTPS REST, sync", (770, 726), "center")

# adapters -> externals: five connectors leave the right edge of the adapters box and bend once each
ys = [520, 556, 592, 628, 664]
tgt = [352, 422, 492, 562, 632]
labs = ["HTTPS REST; signed\nwebhook in via REST API", "HTTPS REST; webhook\nin via REST API", "SMTP over TLS,\nasync (job)", "HTTPS REST, sync", "HTTPS, sync"]
for i, (y, t, lab) in enumerate(zip(ys, tgt, labs)):
    bx = 918 + 9 * i
    link([(870, y), (bx, y), (bx, t), (EX, t)], "", None)
    cv.text(1032, t - 12, lab, size=6.5, ha="center", va="center", ls=1.1, bg="white")

# AI engines -> LLM providers: below the adapters box
link([(520, 576), (520, 890), (1100, 890)], "HTTPS REST, sync; timeout 30 s (assistant), 90 s (reading)", (700, 878), "center")

cv.text(40, 950, "Notes", size=8.5, weight="bold", ha="left")
cv.text(40, 968, "Server push: SSE stream GET /me/notifications/stream (async, process-local).  Robot commands: rows of table robot_commands, delivered when the agent polls (async).", size=7.6, ha="left")
cv.text(40, 984, "Background jobs run inside the API process (no external queue). Webhooks of payOS, VNPay, MoMo and GHN enter through the REST API layer (/api/v1/webhooks/...).", size=7.6, ha="left")
cv.text(40, 1000, "Socket = required interface, ball = provided interface. Dashed arrow = dependency inside the Backend API. I-1 = /api/v1 (user API), I-2 = /api/v1/agent (robot agent API).", size=7.6, ha="left")
cv.save(os.path.join(HERE, "01-component.png"))
open(os.path.join(HERE, "01-component.puml"), "w").write("\n".join(PUML + ["@enduml"]))
print("ok")
