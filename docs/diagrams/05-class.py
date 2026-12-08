#!/usr/bin/env python3
"""Class diagram of the core business domain (Report 4, section 3.1). Names are those of the source code (BE/app).
Run: python3 05-class.py   Writes 05-class.png and 05-class.mmd (Mermaid text mirror from the same data, not rendered here)."""
import os
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1730, 1250
cv = Canvas(W, H)
cv.text(W / 2, 20, "Class diagram - core business domain (order, quotation, payment, production)", size=13.5, weight="bold")
LH = 10.6
B = {}
MMD = ["classDiagram"]


def cls(key, x, y, w, name, stereo, attrs=(), ops=(), note=None, fc="white"):
    h = 30 + LH * len(attrs) + 8 + LH * len(ops) + 6
    if not attrs: h -= 8
    if not ops: h -= 6
    b = Box(name, x, y, w, h)
    B[key] = b
    cv.rect(x, y, w, h, fc=fc, ec=GREY)
    cv.rect(x, y, w, 30, fc=FILL2, ec=GREY)
    cv.text(x + w / 2, y + 9, stereo, size=6.8, style="italic", color=GREY)
    cv.text(x + w / 2, y + 21, name, size=8.6, weight="bold")
    yy = y + 30
    if attrs:
        yy += 4
        for a in attrs:
            cv.text(x + 6, yy + LH / 2, a, size=6.7, ha="left")
            yy += LH
        yy += 4
        if ops: cv.line([(x, y + 30 + 4 + LH * len(attrs) + 2), (x + w, y + 30 + 4 + LH * len(attrs) + 2)], color=GREY, lw=0.7)
    else:
        yy += 2
    for o in ops:
        cv.text(x + 6, yy + LH / 2, o, size=6.7, ha="left")
        yy += LH
    MMD.append("class %s {\n  <<%s>>\n%s\n}" % (name.replace(".", "_"), stereo.strip("«»"), "\n".join("  " + t for t in list(attrs) + [o + "" for o in ops])))
    if note:
        cv.text(x + w + 6, y + 10, note, size=6.5, ha="left", style="italic", color="#444444", va="top")
    return b


# ---- column 0: controllers -------------------------------------------------------------------------------------------
C0, WC = 10, 195
cls("r_ord", C0, 50, WC, "orders.router", "«controller»", (), ["POST /orders/{id}/submit", "POST /orders/{id}/cancel"])
cls("r_cq", C0, 276, WC, "customer_quotes.router", "«controller»", (), ["POST /orders/{id}/quotation/approve"])
cls("r_ws", C0, 190, WC, "workshop.router", "«controller»", (), ["quotation and sketch endpoints", "of Staff (UC-25, UC-26)"])
cls("r_sch", C0, 456, WC, "scheduling.router", "«controller»", (), ["POST /manager/orders/{id}/schedule"])
cls("r_pay", C0, 722, WC, "payments.router", "«controller»", (), ["POST /orders/{id}/payments/deposit", "POST /webhooks/payments/payos"])
cls("r_ag", C0, 930, WC, "robot_link.agent_router", "«controller»", (), ["POST /agent/sync", "POST /agent/commands/{id}/result"])

# ---- column 1: services ---------------------------------------------------------------------------------------------
C1, WS = 250, 270
cls("s_ord", C1, 44, WS, "OrderService", "«service»", ("session: Session", "actor: Account"),
    ["create(order_type, quantity)", "submit(order_id, terms_accepted, ...)", "cancel(order_id, reason, refund_account)"])
cls("s_q", C1, 150, WS, "QuotationService", "«service»", ("quotes: QuotationRepository",),
    ["create(order_id, complexity, ...)", "adjust(quotation_id, adjusted_total, reason)", "approve_adjustment(quotation_id)", "send(quotation_id)"])
cls("s_qa", C1, 276, WS, "QuotationApprovalService", "«service»", (), ["approve(order_id, option, deposit_pct, ...)"])
cls("s_sk", C1, 336, WS, "SketchService", "«service»", ("sketches: SketchRepository",),
    ["generate(order_id, paper_size, ...)", "create_manual(order_id, trajectory, ...)", "edit_strokes(order_id, version, op, ...)"])
cls("s_sch", C1, 456, WS, "SchedulingService", "«service»", ("jobs: JobRepository",),
    ["suggest(order_id)", "schedule(order_id, technician_id, slot_start, ...)", "reschedule(job_id, ...)", "unschedule(job_id, reason)"])
cls("s_snap", C1, 592, WS, "SnapshotService", "«service»", (),
    ["issue(order, actor_id)", "try_issue(order)", "check(snap, order_id, sketch_id, ...)", "revoke(snap, reason, actor_id)"])
cls("s_pay", C1, 718, WS, "PaymentService", "«service»", ("payments: PaymentRepository",),
    ["start_deposit(order_id, gateway)", "handle_payos_webhook(body)", "handle_vnpay_ipn(params)", "handle_momo_ipn(body)", "_settle(payment, ...)"])
cls("s_eta", C1, 858, WS, "EtaService", "«service»", (), ["estimate(order, start)", "set_initial(order, quoted)", "apply(order, proposed, reason)"])
cls("s_rl", C1, 952, WS, "RobotLinkService", "«service»", ("hub: RobotHub",),
    ["create_command(robot_id, job_id, kind, params, ...)", "sync(robot_id, agent_id, status, frames, ...)", "finish_command(robot_id, command_id, ok, ...)"])

# ---- column 2: repositories -----------------------------------------------------------------------------------------
C2, WR = 620, 210
cls("p_ord", C2, 50, WR, "OrderRepository", "«repository»", (), ["get(order_id, lock): Order", "claim(order_id, staff_id): bool"])
cls("p_q", C2, 152, WR, "QuotationRepository", "«repository»", (), ["live(order_id): Quotation", "latest(order_id, statuses)", "overdue(now): list[Quotation]"])
cls("p_sk", C2, 340, WR, "SketchRepository", "«repository»", (), ["final(order_id): Sketch", "next_version(order_id): int"])
cls("p_job", C2, 460, WR, "JobRepository", "«repository»", (), ["active_for_order(order_id): ProductionJob", "busy(since, exclude_job_id)"])
cls("p_pay", C2, 722, WR, "PaymentRepository", "«repository»", (), ["by_txn(gateway, txn_id, lock): Payment", "success(order_id, ptype): Payment"])

# ---- domain rules (pure functions) ----------------------------------------------------------------------------------
cls("d_qr", C2, 236, WR, "quotation_rules", "«module»", (), ["classify_adjustment(computed, adjusted,", "    threshold)"], fc="#fafafa")
cls("d_pr", C2, 830, WR, "payment_rules", "«module»", (), ["resolve_deposit(total, min_pct,", "    requested_pct)"], fc="#fafafa")

# ---- entities (cluster) ---------------------------------------------------------------------------------------------
E0, E1, E2, WE = 870, 1180, 1490, 190
ent_attrs = {
    "Order": ["code, order_type", "order_status: OrderStatus", "production_status: ProductionStatus", "eta, total_amount, deposit_pct"],
    "Quotation": ["version, status: QuotationStatus", "computed_total, adjusted_total", "adjustment_status, valid_until"],
    "Sketch": ["version, content_hash", "is_final, similarity_score"],
    "Payment": ["type, amount, gateway", "status: PaymentStatus", "gateway_txn_id, refund_of_id"],
    "ProductionJob": ["status: JobStatus", "slot_start, slot_end", "snapshot_id, package_hash"],
    "ProductionSnapshot": ["package_id, payload_sha256", "signature, revoked_at"],
    "RobotCommand": ["kind, status", "idempotency_key", "expires_at, finished_at"],
}
cls("e_sk", E0, 120, WE, "Sketch", "«entity»", ent_attrs["Sketch"])
cls("e_q", E1, 120, WE, "Quotation", "«entity»", ent_attrs["Quotation"])
cls("e_o", E1, 340, WE, "Order", "«entity»", ent_attrs["Order"])
cls("e_p", E0, 340, WE, "Payment", "«entity»", ent_attrs["Payment"])
cls("e_j", E2, 340, WE, "ProductionJob", "«entity»", ent_attrs["ProductionJob"])
cls("e_sn", E2, 120, WE, "ProductionSnapshot", "«entity»", ent_attrs["ProductionSnapshot"])
cls("e_c", E2, 560, WE, "RobotCommand", "«entity»", ent_attrs["RobotCommand"])


def dep(pts, label=None, lp=None):
    cv.arrow(pts, kind="open", ls="--", lw=0.9)
    if label:
        cv.text(lp[0], lp[1], label, size=6.4, bg="white", style="italic")


# controllers -> services (dependency)
dep([(C0 + WC, 90), (C1, 90)])
dep([(C0 + WC, 305), (C1, 305)])            # customer_quotes -> QuotationApprovalService
dep([(C0 + WC, 215), (C1, 215)])            # workshop -> QuotationService
cv.line([(C0 + WC + 40, 215), (C0 + WC + 40, 380)], ls="--", lw=0.9); cv.arrow([(C0 + WC + 40, 380), (C1, 380)], ls="--", lw=0.9, kind="open")  # workshop -> SketchService
dep([(C0 + WC, 480), (C1, 480)])            # scheduling
dep([(C0 + WC, 750), (C1, 750)])            # payments
dep([(C0 + WC, 975), (C1, 975)])            # agent router
# services -> repositories
dep([(C1 + WS, 100), (C2, 100)])
dep([(C1 + WS, 200), (C2, 200)])
dep([(C1 + WS, 380), (C2, 380)])
dep([(C1 + WS, 500), (C2, 500)])
dep([(C1 + WS, 760), (C2, 760)])
dep([(C1 + WS, 244), (C2, 244)])            # QuotationService -> quotation_rules
# service -> service
dep([(C1 + 200, 456 + 118), (C1 + 200, 592)], "uses", (C1 + 222, 580))
dep([(C1 + 60, 718), (C1 + 60, 592 + 77)], "uses", (C1 + 82, 705))
dep([(C1 + 120, 858), (C1 + 120, 826)], "uses", (C1 + 142, 842))

# ---- associations between entities ----------------------------------------------------------------------------------
def assoc(pts, ma, mb, label=None, lp=None):
    cv.line(pts, lw=1.0)
    for (p, q, m) in ((pts[0], pts[1], ma), (pts[-1], pts[-2], mb)):
        dx, dy = q[0] - p[0], q[1] - p[1]; n = math.hypot(dx, dy) or 1
        ux, uy = dx / n, dy / n
        cv.text(p[0] + ux * 12 - uy * 8 * (1 if abs(ux) > 0.5 else 1), p[1] + uy * 12 + (-8 if abs(ux) > 0.5 else 0) + (0 if abs(ux) > 0.5 else 0) + (ux * 8 if abs(uy) > 0.5 else 0), m, size=6.8, ha="center")
    if label:
        cv.text(lp[0], lp[1], label, size=6.5, style="italic", bg="white")


bq, bo, bs, bp, bj, bn, bc = B["e_q"], B["e_o"], B["e_sk"], B["e_p"], B["e_j"], B["e_sn"], B["e_c"]
assoc([bo.pt("top", 0), bq.pt("bottom", 0)], "1", "0..*", "is quoted by", (bo.cx + 40, (bq.y + bq.h + bo.y) / 2))
yy1 = bs.y + 40
assoc([(bq.x, yy1), (bs.x + bs.w, yy1)], "0..*", "1", "is based on", ((bq.x + bs.x + bs.w) / 2, yy1 - 9))
yy2 = bo.y + 40
assoc([(bo.x, yy2), (bp.x + bp.w, yy2)], "1", "0..*", "is paid by", ((bo.x + bp.x + bp.w) / 2, yy2 - 9))
assoc([(bo.x + bo.w, yy2), (bj.x, yy2)], "1", "0..*", "is produced in", ((bo.x + bo.w + bj.x) / 2, yy2 - 9))
assoc([bj.pt("top", 0), bn.pt("bottom", 0)], "0..*", "0..1", "is authorised by", (bj.cx + 52, (bn.y + bn.h + bj.y) / 2))
assoc([bj.pt("bottom", 0), bc.pt("top", 0)], "1", "0..*", "is driven by", (bj.cx + 40, (bj.y + bj.h + bc.y) / 2))
# Order -> Sketch (Z route above the Order/Quotation gap)
yz = bq.y + bq.h + 36
assoc([bo.pt("top", -60), (bo.cx - 60, yz), (bs.cx, yz), bs.pt("bottom", 0)], "1", "0..*", "is prepared as", (bs.cx + 60, yz - 8))
# Order -> Sketch Z crosses nothing: the Order-Quotation line is at the Order's centre x

# notes (business rules implemented by the services)
notes = [
    (C1, 1150, "BR-22: the quotation is sent only with a final sketch (QuotationService.send)"),
    (C1, 1164, "BR-25: after the send the order waits for the privacy decision (AWAITING_PRIVACY)"),
    (C1, 1178, "BR-15 / BR-16: ETA computed from the schedule; a postponement needs a reason and a notice (EtaService)"),
    (C1, 1192, "BR-19: a REAL run starts only from the workstation session (RobotLinkService, require_real_write_ready)"),
    (C1, 1206, "BR-10 / BR-24: the deposit is confirmed only through the gateway, by an idempotent webhook (PaymentService.handle_payos_webhook)"),
]
cv.text(C1, 1130, "Business rules carried by these classes (class table in section 3.1)", size=7.6, weight="bold", ha="left")
for x, y, t in notes:
    cv.text(x, y, t, size=6.9, ha="left")
cv.text(E0, 1150, "Legend: dashed open arrow = dependency (uses); plain line = association with multiplicity;", size=6.9, ha="left")
cv.text(E0, 1164, "repositories read and write the entities shown on the right; they are not drawn as arrows to keep the figure readable.", size=6.9, ha="left")
cv.save(os.path.join(HERE, "05-class.png"))
open(os.path.join(HERE, "05-class.mmd"), "w").write("\n".join(MMD))
print("ok")
