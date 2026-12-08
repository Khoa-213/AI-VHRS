#!/usr/bin/env python3
"""Figure 3 - UML deployment diagram of AI-VHRS (Report 4, section 1.2). Run: python3 02-deployment.py"""
import os
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1320, 960
cv = Canvas(W, H)
cv.text(W / 2, 20, "Deployment diagram - AI-VHRS", size=14, weight="bold")
D = 12


def node(x, y, w, h, stereo, name, sub=""):
    cv.poly([(x, y + D), (x + D, y), (x + w, y), (x + w - D, y + D)], fc="#ececec")
    cv.poly([(x + w - D, y + D), (x + w, y), (x + w, y + h - D), (x + w - D, y + h)], fc="#dcdcdc")
    cv.rect(x, y + D, w - D, h - D, fc="white", ec=GREY)
    cv.text(x + (w - D) / 2, y + D + 10, stereo, size=7.2, style="italic", color=GREY)
    cv.text(x + (w - D) / 2, y + D + 24, name, size=9.5, weight="bold")
    if sub:
        cv.text(x + (w - D) / 2, y + D + 36, sub, size=7.3, color="#444444", va="top")


def env(x, y, w, h, name, sub=""):       # nested execution environment (plain box)
    cv.rect(x, y, w, h, fc="#f6f6f6", ec=GREY, lw=0.9)
    cv.text(x + w / 2, y + 9, "«executionEnvironment»", size=6.8, style="italic", color=GREY)
    cv.text(x + w / 2, y + 22, name, size=8.4, weight="bold")
    return y + 30


def art(x, y, w, h, text):
    cv.rect(x, y, w, h, fc="white", ec=GREY, lw=0.9)
    cv.text(x + w / 2, y + 8, "«artifact»", size=6.6, style="italic", color=GREY)
    cv.text(x + w / 2, y + 8 + (h - 8) / 2 + 2, text, size=7.4, ls=1.15)


def lab(x, y, t, ha="center"):
    cv.text(x, y, t, size=7.3, ha=ha, bg="white", ls=1.15)


# ---- user side -----------------------------------------------------------------------------------------------------
node(40, 60, 330, 165, "«device»", "User computer or phone", "Customer, Staff, Manager, Admin")
y0 = env(56, 126, 288, 86, "Web browser")
art(70, y0 + 6, 260, 38, "Web app (React SPA bundle,\nrunning in the browser)")

node(40, 440, 330, 175, "«device»", "Technical Staff computer", "Windows desktop")
y1 = env(56, 506, 288, 96, "Flutter runtime")
art(70, y1 + 6, 260, 46, "Desktop application\n(Flutter, Dart; connects to the\nbackend only)")

# ---- Vercel ---------------------------------------------------------------------------------------------------------
node(500, 60, 340, 135, "«cloud node»  Vercel", "Static hosting (CDN)")
art(520, 138, 290, 44, "FE build (Vite): index.html, JS and CSS;\nevery path rewritten to /index.html")

# ---- Render ---------------------------------------------------------------------------------------------------------
node(500, 270, 340, 225, "«cloud node»  Render, Singapore", "Web service (Starter plan)")
y2 = env(516, 336, 308, 148, "Docker container (Python 3.11)")
art(528, y2 + 6, 284, 50, "uvicorn app.main:app, 1 worker,\nport 10000 (HTTPS 443 at the Render edge);\nBackend API and background jobs")
cv.text(670, y2 + 70, "pre-deploy command: alembic upgrade head;\nhealth check: GET /api/v1/health", size=7.2, color="#444444", va="top")

# ---- Supabase -------------------------------------------------------------------------------------------------------
node(960, 270, 320, 225, "«cloud node»  Supabase, Singapore", "Managed PostgreSQL and Storage")
y3 = env(976, 336, 288, 62, "PostgreSQL")
art(988, y3 + 4, 264, 24, "AI-VHRS database (56 tables)")
y4 = env(976, 408, 288, 72, "Storage")
art(988, y4 + 4, 264, 32, "bucket order-inputs (private; signed links)")

# ---- workshop -------------------------------------------------------------------------------------------------------
node(500, 580, 340, 165, "«device»", "Workshop workstation (wired to the robot)", "Windows PC; Robot Agent must run here for a REAL run (BR-19)")
y5 = env(516, 654, 308, 78, "Python 3.11 (vhrs_agent)")
art(528, y5 + 4, 284, 36, "Robot Agent; local page on 127.0.0.1:8765\n(this computer only)")
node(500, 810, 190, 80, "«device»", "Fairino FR3 controller", "robot arm")
node(720, 810, 190, 80, "«device»", "ESP32 gripper controller", "USB serial")

# ---- external services ----------------------------------------------------------------------------------------------
EX = 1030
ext = [("Payment gateways", "payOS, VNPay, MoMo", 545),
       ("GHN", "carrier", 615),
       ("SMTP mail server", "notification mail", 685),
       ("Google and Firebase", "ID token check, phone proof", 755),
       ("LLM providers", "Gemini, Anthropic, OpenAI", 825)]
cv.text(EX + 130, 500, "External services (internet)", size=8.5, weight="bold")
for n, s, yc in ext:
    node(EX, yc - 28, 260, 60, "«external»", n, s)

# ---- connections ----------------------------------------------------------------------------------------------------
def conn(pts, text=None, tp=None, **kw):
    cv.line(pts, **kw)
    if text:
        lab(tp[0], tp[1], text)


conn([(344, 150), (500, 120)] if False else [(370, 120), (500, 120)], "HTTPS 443\nloads the app", (435, 104))
conn([(205, 210), (205, 375), (500, 375)], "HTTPS 443, REST/JSON\nand SSE", (350, 360))
conn([(370, 520), (420, 520), (420, 440), (500, 440)], "HTTPS 443,\nREST/JSON", (420, 480))
conn([(670, 580), (670, 495)], "HTTPS 443, POST\n/agent/sync every 1 s\n(outbound only)", (670, 538))
conn([(840, 300), (960, 300)], "PostgreSQL over TLS,\nport 5432 (pooler)", (900, 284))
conn([(840, 345), (960, 345)], "HTTPS 443,\nStorage REST", (900, 329))
conn([(595, 745), (595, 810)], "Fairino SDK,\nTCP/IP", (595, 778))
conn([(815, 745), (815, 810)], "serial,\nUSB", (815, 778))
# five outbound connectors from the Render node to the external services
for i, (n, sub, yc) in enumerate(ext):
    bx = 892 - 10 * i
    ry = 365 + 15 * i
    cv.line([(840, ry), (bx, ry), (bx, yc), (EX, yc)])
lab(985, 531, "HTTPS 443; webhook in", ha="center")
lab(985, 601, "HTTPS 443; webhook in", ha="center")
lab(985, 671, "SMTP over TLS", ha="center")
lab(985, 741, "HTTPS 443", ha="center")
lab(985, 811, "HTTPS 443", ha="center")

cv.text(40, 920, "Notes: the Web application is downloaded from Vercel and then talks to the Render service directly. Supabase, Render and the external services are reached over the internet; the workshop workstation only makes", size=7.4, ha="left")
cv.text(40, 934, "outbound calls to Render, so no inbound port is opened for the agent (8765 is bound to 127.0.0.1). Environments other than production (local, CI with a throw-away PostgreSQL) are described in Report 6.", size=7.4, ha="left")
cv.save(os.path.join(HERE, "02-deployment.png"))
print("ok")
