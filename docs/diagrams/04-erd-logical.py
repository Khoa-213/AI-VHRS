#!/usr/bin/env python3
"""Logical ERDs of AI-VHRS (Report 4, section 2.2), one figure per subsystem because the schema has 56 tables.
Columns, keys and nullability are read from schema.json (generated from BE/database/AI-VHRS_database_full.sql by gen_schema.py).
Writes 04a..04h PNG files and 04-erd-logical.dbml (DBML of the same tables). Run: python3 04-erd-logical.py"""
import json, os, re, math
from dg import *

HERE = os.path.dirname(os.path.abspath(__file__))
S = json.load(open(os.path.join(HERE, "schema.json")))["tables"]
FS = 6.9
RH = 11.0

SPECS = {
 "04a-erd-accounts": ("Logical ERD 1 of 8 - Accounts, sessions, audit and notifications", [
    ("roles", 2, 0, ["id", "code", "name", "description"]),
    ("accounts", 2, 1, ["id", "role_id", "email", "password_hash", "full_name", "phone", "phone_verified_at", "status", "locked_until", "created_by"]),
    ("system_settings", 4, 1, ["key", "value", "updated_by", "updated_at"]),
    ("auth_sessions", 0, 2, ["id", "account_id", "expires_at", "revoked_at", "ip_address"]),
    ("phone_otps", 1, 2, ["id", "account_id", "phone", "otp_hash", "expires_at", "attempt_count", "used_at"]),
    ("ai_chat_consents", 2, 2, ["id", "account_id", "policy_version", "accepted_at", "withdrawn_at"]),
    ("audit_logs", 3, 2, ["id", "actor_id", "action", "entity_type", "entity_id", "reason", "created_at"]),
    ("notifications", 4, 2, ["id", "account_id", "order_id", "type", "channel", "is_read", "created_at"]),
 ], {"notifications.order_id": "orders (Figure 5)"}),
 "04b-erd-orders": ("Logical ERD 2 of 8 - Orders, inputs, handwriting styles, readings and messages", [
    ("templates", 0, 0, ["id", "code", "name", "kind", "is_active", "created_by"]),
    ("handwriting_styles", 1, 0, ["id", "owner_id", "source_order_id", "name", "status", "keep_consent", "approved_by", "approved_at"]),
    ("handwriting_style_pages", 2, 0, ["id", "style_id", "page_no", "file_url", "read_result"]),
    ("order_inputs", 0, 1, ["id", "order_id", "kind", "sort_order", "file_url", "text_content", "template_id", "handwriting_style_id", "quality_result", "canvas_data"]),
    ("product_certificates", 2, 1, ["id", "order_id", "code", "created_at"]),
    ("orders", 1, 1, ["id", "code", "customer_id", "order_type", "order_status", "production_status", "paper_type_id", "pen_type_id", "ink_color_id", "assigned_staff_id", "eta", "total_amount", "deposit_pct", "current_sketch_revision_id"]),
    ("htr_readings", 0, 2, ["id", "order_id", "input_id", "status", "provider", "model", "transcript", "consent_by", "consent_text"]),
    ("status_histories", 2, 2, ["id", "order_id", "job_id", "state_type", "from_status", "to_status", "old_eta", "new_eta", "actor_id"]),
    ("messages", 1, 2, ["id", "order_id", "sender_id", "body", "kind", "read_at", "created_at"]),
 ], {"handwriting_styles.owner_id": "accounts (Figure 4)", "handwriting_styles.source_order_id": "", "orders.customer_id": "accounts (Figure 4)",
     "orders.assigned_staff_id": "accounts (Figure 4)", "orders.paper_type_id": "paper_types (Figure 6)", "orders.current_sketch_revision_id": "sketch_revisions (Figure 7)",
     "status_histories.job_id": "production_jobs (Figure 8)", "messages.sender_id": "accounts (Figure 4)"}),
 "04c-erd-catalog": ("Logical ERD 3 of 8 - Material catalogue and the studio", [
    ("paper_types", 0, 0, ["id", "code", "name", "gsm", "size", "unit_price", "stock_qty", "is_active", "sheet_width_mm", "sheet_height_mm"]),
    ("paper_pen_compats", 1, 0, ["paper_type_id", "pen_type_id", "is_compatible", "note"]),
    ("pen_types", 2, 0, ["id", "code", "name", "category", "stroke_width_mm", "f_target_n", "v_max_mm_s", "surcharge", "stock_qty", "is_active"]),
    ("ink_colors", 2, 1, ["id", "pen_type_id", "name", "hex_code", "unit_price", "stock_qty", "is_active"]),
    ("studio_drafts", 0, 1, ["id", "customer_id", "mode", "status", "current_revision_id", "order_id", "created_at"]),
    ("studio_revisions", 1, 1, ["id", "draft_id", "parent_id", "seq", "content", "author", "tool_name"]),
 ], {"studio_drafts.customer_id": "accounts (Figure 4)", "studio_drafts.current_revision_id": "", "paper_pen_compats.updated_by": "accounts (Figure 4)"}),
 "04d-erd-sketch-quote-payment": ("Logical ERD 4 of 8 - Quotations, approvals, payments and production snapshots", [
    ("pricing_configs", 0, 0, ["id", "version", "is_active", "adjust_threshold_pct", "p_min_pct", "created_by"]),
    ("sketches", 1, 0, ["id", "order_id", "version", "content_hash", "is_final"]),
    ("quotations", 1, 1, ["id", "order_id", "version", "sketch_id", "pricing_config_id", "status", "computed_total", "adjusted_total", "adjustment_status", "final_total", "valid_until"]),
    ("sketch_approvals", 0, 2, ["id", "order_id", "quotation_id", "sketch_id", "sketch_version", "chosen_option", "total", "approved_at"]),
    ("payments", 1, 2, ["id", "order_id", "type", "amount", "gateway", "gateway_txn_id", "status", "refund_of_id", "paid_at"]),
    ("production_snapshots", 2, 2, ["id", "package_id", "order_id", "sketch_id", "quotation_id", "payment_id", "payload_sha256", "signature", "revoked_at"]),
 ], {}),
 "04e-erd-production": ("Logical ERD 5 of 8 - Production jobs, calibration, quality and stock", [
    ("production_jobs", 1, 1, ["id", "order_id", "sketch_id", "robot_id", "technician_id", "snapshot_id", "status", "slot_start", "slot_end", "package_hash", "progress_pct"]),
    ("job_events", 0, 0, ["id", "job_id", "event_type", "actor_id", "incident_id", "occurred_at"]),
    ("incidents", 1, 0, ["id", "job_id", "robot_id", "reported_by", "type", "resolved_at"]),
    ("calibrations", 2, 0, ["id", "job_id", "robot_id", "technician_id", "paper_type_id", "pen_type_id", "is_valid", "created_at"]),
    ("product_photos", 0, 2, ["id", "order_id", "job_id", "uploaded_by", "kind", "url", "qc_result"]),
    ("quality_evaluations", 1, 2, ["id", "photo_id", "job_id", "order_id", "sketch_id", "method", "verdict"]),
    ("stock_movements", 2, 2, ["id", "kind", "item_kind", "item_id", "quantity", "job_id", "receipt_id"]),
    ("stock_receipts", 3, 2, ["id", "code", "supplier", "received_on", "client_ref"]),
    ("material_profiles", 4, 1, ["id", "paper_type_id", "pen_type_id", "ink_color_id", "robot_id", "line_width_mm", "v_max_mm_s", "status"]),
    ("paper_positions", 3, 1, ["id", "robot_id", "paper_type_id", "paper_size", "sheet", "is_active"]),
    ("robots", 3, 0, ["id", "code", "robot_type", "status"]),
    ("paper_types", 4, 0, ["id", "code", "name", "size"]),
 ], {"production_jobs.order_id": "orders (Figure 5)", "production_jobs.sketch_id": "sketches (Figure 7)", "production_jobs.robot_id": "robots (Figure 9)",
     "production_jobs.snapshot_id": "production_snapshots (Figure 7)", "production_jobs.technician_id": "accounts (Figure 4)",
     "calibrations.paper_type_id": "paper_types (Figure 6)", "material_profiles.paper_type_id": "paper_types (Figure 6)", "material_profiles.robot_id": "robots (Figure 9)",
     "product_photos.order_id": "orders (Figure 5)", "quality_evaluations.order_id": "orders (Figure 5)", "quality_evaluations.sketch_id": "sketches (Figure 7)",
     "calibrations.robot_id": "robots (Figure 9)", "incidents.robot_id": "robots (Figure 9)", "paper_positions.robot_id": "robots (Figure 9)"}),
 "04f-erd-robot": ("Logical ERD 6 of 8 - Robots, agents, commands, runs and alerts", [
    ("robots", 1, 0, ["id", "code", "robot_type", "station", "status", "is_simulated", "connection_state", "last_seen_at", "sdk_version"]),
    ("technician_robots", 0, 0, ["robot_id", "technician_id", "assigned_by", "assigned_at"]),
    ("robot_agents", 2, 0, ["id", "robot_id", "key_hash", "kind", "instance_id", "last_seen_at", "expires_at", "revoked_at"]),
    ("robot_commands", 0, 1, ["id", "robot_id", "job_id", "kind", "params", "status", "idempotency_key", "created_at", "expires_at", "delivered_at", "finished_at"]),
    ("robot_runs", 1, 1, ["id", "run_id", "job_id", "robot_id", "mode", "dry_run", "started_at", "ended_at", "completed_strokes", "total_strokes", "authorized_by"]),
    ("robot_alerts", 2, 1, ["id", "robot_id", "job_id", "run_id", "code", "level", "raised_at", "acknowledged_at", "resolved_at"]),
    ("alert_catalog", 2, 2, ["code", "level", "title_vi", "estop_advised", "notify_roles", "is_active"]),
 ], {"robot_commands.job_id": "production_jobs (Figure 8)", "robot_runs.job_id": "production_jobs (Figure 8)", "robot_alerts.job_id": "production_jobs (Figure 8)",
     "technician_robots.technician_id": "accounts (Figure 4)", "robot_agents.account_id": "accounts (Figure 4)"}),
 "04g-erd-delivery-review": ("Logical ERD 7 of 8 - Delivery, reviews and showcase", [
    ("shipments", 0, 0, ["id", "order_id", "carrier", "waybill_code", "fee", "status", "delivered_at"]),
    ("reviews", 0, 1, ["id", "order_id", "customer_id", "rating", "comment", "hidden_at"]),
    ("review_photos", 1, 1, ["id", "review_id", "url", "sort_order"]),
    ("showcase_posts", 2, 1, ["id", "image_url", "title", "order_type", "posted_by", "is_visible"]),
    ("orders", 1, 0, ["id", "code", "customer_id", "order_status"]),
    ("accounts", 2, 0, ["id", "email", "full_name", "status"]),
 ], {"reviews.customer_id": "accounts (Figure 4)", "showcase_posts.posted_by": "accounts (Figure 4)", "shipments.created_by": "accounts (Figure 4)"}),
 "04h-erd-ai": ("Logical ERD 8 of 8 - Sketch versions and the AI assistant (AI-03)", [
    ("sketch_regions", 0, 0, ["id", "sketch_id", "page_no", "region_no", "label", "confidence", "text", "source"]),
    ("sketches", 1, 0, ["id", "order_id", "version", "created_by", "trajectory_uri", "similarity_score", "content_hash", "is_final", "source_revision_id"]),
    ("sketch_revisions", 2, 0, ["id", "order_id", "parent_id", "seq", "author", "actor_id", "tool_name", "geometry_uri", "geometry_hash"]),
    ("ai_tool_calls", 2, 1, ["id", "message_id", "name", "args", "ok", "duration_ms", "sketch_revision_id"]),
    ("ai_proposals", 3, 1, ["id", "order_id", "session_id", "message_id", "parent_proposal_id", "status", "base_state_hash", "changes", "sketch_revision_id", "decided_at"]),
    ("ai_messages", 1, 2, ["id", "session_id", "role", "content", "status", "provider", "model", "latency_ms", "cost_usd", "client_ref"]),
    ("ai_sessions", 2, 2, ["id", "customer_id", "draft_id", "order_id", "provider", "model", "consented_at", "last_message_at", "deleted_at"]),
 ], {}),
}


OVER = {
 '04d-erd-sketch-quote-payment': {'quotations.pricing_config_id': ('left', 'bottom', 0, 0)},
}


def short_type(t):
    t = t.lower()
    t = re.sub(r"character varying", "varchar", t)
    t = re.sub(r"timestamp with time zone", "timestamptz", t)
    t = re.sub(r"timestamp without time zone", "timestamp", t)
    t = t.replace("public.", "").replace("double precision", "float8")
    return t[:18]


class TBox(Box):
    pass


HOME = {}
for _i, _v in enumerate(SPECS.values()):
    for _t in _v[1]:
        if _t[0] not in HOME or _t[0] != 'orders':
            HOME.setdefault(_t[0], 4 + _i)
HOME['orders'] = 5
HOME['sketches'] = 11
HOME['robots'] = 9



FH = 9.0
def footer(d, shown):
    """UNIQUE (composite) and named CHECK constraints of a table, as notes under the box (max 4 lines)."""
    out, seen = [], set()
    for u in d["unique"]:
        if len(u) > 1: out.append("UNIQUE (%s)" % ", ".join(u)); seen.add(", ".join(u))
    for i in d["indexes"]:
        if i["unique"] and i["cols"] not in seen and "," in i["cols"] or (i["unique"] and i["partial"]):
            if i["cols"] not in seen:
                out.append("UNIQUE (%s)%s" % (i["cols"], " partial" if i["partial"] else "")); seen.add(i["cols"])
    for c in d["checks"]:
        if c["name"].startswith("chk_"): out.append("CHECK " + c["name"])
    if len(out) > 4:
        out = out[:3] + ["+ %d more notes: see section 2.2" % (len(out) - 3)]
    return [o if len(o) <= 70 else o[:67] + "..." for o in out]

# Tables repeated only so that a table whose parents live in another figure is not left alone:
# only the listed child tables are drawn to the repeated table; the other keys are listed under the figure.
STUB = {"04e-erd-production": {"robots": {"material_profiles", "paper_positions"}, "paper_types": {"material_profiles", "paper_positions"}},
        "04g-erd-delivery-review": {"orders": {"shipments"}, "accounts": {"showcase_posts"}}}


def build(fname, title, tabs, notes, over=None):
    over = over or {}
    names = {t[0] for t in tabs}
    cv0 = Canvas(100, 100)
    boxes, meta = {}, {}
    for (name, col, row, cols) in tabs:
        d = S[name]
        coldef = {c["name"]: c for c in d["columns"]}
        fkcols = {c for f in d["fk"] for c in f["cols"]}
        rows = []
        for c in cols:
            cd = coldef[c]
            uq1 = any(u == [c] for u in d["unique"]) or any(i["unique"] and not i["partial"] and i["cols"] == c for i in d["indexes"])
            flag = " ".join(x for x in ("PK" if c in d["pk"] else "", "FK" if c in fkcols else "", "UQ" if (uq1 and c not in d["pk"]) else "") if x)
            rows.append((flag, c, short_type(cd["type"]), cd["notnull"]))
        foot = footer(d, set(cols))
        wname = cv0.measure(name, 8.4, "bold")[0] + 24
        wrow = max(cv0.measure("%s  %s" % (r[1], r[2]), FS)[0] for r in rows) + 70
        wfoot = max([cv0.measure(f, FS - 0.7)[0] for f in foot] or [0]) + 16
        w = max(wname, wrow, wfoot, 150)
        meta[name] = (rows, w, 24 + RH * len(rows) + 6 + (FH * len(foot) + 6 if foot else 0), d, foot)
    cols_n = max(t[1] for t in tabs) + 1
    rows_n = max(t[2] for t in tabs) + 1
    colw = [max([meta[t[0]][1] for t in tabs if t[1] == c] or [150]) for c in range(cols_n)]
    rowh = [max([meta[t[0]][2] for t in tabs if t[2] == r] or [60]) for r in range(rows_n)]
    GX, GY = 100, 96
    xs = [30 + sum(colw[:c]) + GX * c for c in range(cols_n)]
    ys = [60 + sum(rowh[:r]) + GY * r for r in range(rows_n)]
    W = xs[-1] + colw[-1] + 40
    H = ys[-1] + rowh[-1] + 150
    cv = Canvas(W, H)
    cv.text(W / 2, 22, title, size=13, weight="bold")
    for (name, col, row, cols) in tabs:
        rws, w, h, d, foot = meta[name]
        b = Box(name, xs[col], ys[row], w, h)
        boxes[name] = (b, col, row)
        cv.rect(b.x, b.y, w, h, fc="white", ec=GREY)
        cv.rect(b.x, b.y, w, 24, fc=FILL2, ec=GREY)
        cv.text(b.x + w / 2, b.y + 12, name, size=8.4, weight="bold")
        for i, (flag, c, t, nn) in enumerate(rws):
            y = b.y + 24 + RH * i + RH / 2 + 3.2
            cv.text(b.x + 8, y, flag, size=FS - 0.4, ha="left", va="baseline", weight="bold", color="#444444")
            cv.text(b.x + 46, y, ("* " if (nn or "PK" in flag) else "  ") + c, size=FS, ha="left", va="baseline", weight="bold" if "PK" in flag else "normal")
            cv.text(b.x + w - 8, y, t, size=FS - 0.6, ha="right", va="baseline", color="#555555")
            note = notes.get("%s.%s" % (name, c))
        if foot:
            fy = b.y + 24 + RH * len(rws) + 6
            cv.line([(b.x, fy), (b.x + w, fy)], lw=0.6, color=GREY)
            for k, ft in enumerate(foot):
                cv.text(b.x + 8, fy + 3 + FH * k + 7, ft, size=FS - 0.7, ha="left", va="baseline", color="#444444")
    # references to tables drawn in other figures
    for (name, col, row, cols) in tabs:
        b = boxes[name][0]
        for key, ref in notes.items():
            tn, cn = key.split(".")
            if tn == name and cn in cols and ref:
                i = cols.index(cn)
                pass
    # relations inside this figure
    rels = []
    for (name, col, row, cols) in tabs:
        d = S[name]
        for f in d["fk"]:
            if f["ref"] in STUB.get(fname, {}) and name not in STUB[fname][f["ref"]]:
                continue
            if f["ref"] in names and len(f["cols"]) == 1 and f["cols"][0] in cols or (f["ref"] in names and name != f["ref"] and f["cols"][0] in cols):
                rels.append((name, f))
    # allocate attach offsets per (box, side)
    plan = []
    for name, f in rels:
        a, ca, ra = boxes[name]
        b, cb, rb_ = boxes[f["ref"]]
        if name == f["ref"]:
            plan.append((name, f, "self", "self"))
            continue
        key = "%s.%s" % (name, f["cols"][0])
        if key in over:
            plan.append((name, f, over[key][0], over[key][1]))
            continue
        if ra == rb_:
            sa, sb = ("right", "left") if ca < cb else ("left", "right")
        elif ra < rb_:
            sa, sb = "bottom", "top"
        else:
            sa, sb = "top", "bottom"
        plan.append((name, f, sa, sb))
    use = {}
    for name, f, sa, sb in plan:
        if sa == "self": continue
        use.setdefault((name, sa), []).append((name, f, "a"))
        use.setdefault((f["ref"], sb), []).append((name, f, "b"))
    def offset(box, side, item):
        lst = use[(box, side)]
        # order by the x (or y) of the other end so lines do not cross near the box
        def key(it):
            other = it[1]["ref"] if it[2] == "a" else it[0]
            ob = boxes[other][0]
            return ob.cx if side in ("top", "bottom") else ob.cy
        lst.sort(key=key)
        i = lst.index(item)
        bx = boxes[box][0]
        span = (bx.w if side in ("top", "bottom") else bx.h) - 40
        step = min(18, span / max(len(lst), 1))
        return (i - (len(lst) - 1) / 2) * step
    band = {}
    for name, f, sa, sb in plan:
        a = boxes[name][0]
        if sa == "self":
            ca_ = S[name]["columns"]
            y1, y2 = a.y + 34, a.y + 56
            pts = [(a.x + a.w, y1), (a.x + a.w + 22, y1), (a.x + a.w + 22, y2), (a.x + a.w, y2)]
            cv.line(pts)
            cv.crow(pts[0], (1, 0), "zero_many")
            cv.crow(pts[-1], (1, 0), "zero_one")
            continue
        b = boxes[f["ref"]][0]
        oa = offset(name, sa, (name, f, "a"))
        ob = offset(f["ref"], sb, (name, f, "b"))
        key = "%s.%s" % (name, f["cols"][0])
        if key in over:
            oa, ob = over[key][2], over[key][3]
        mid = None
        if sa in ("bottom", "top") and abs(a.cx + oa - (b.cx + ob)) > 0.5:
            ra, rb2 = boxes[name][2], boxes[f["ref"]][2]
            upper = min(ra, rb2)
            k = band.get(upper, 0)
            band[upper] = k + 1
            base = ys[upper] + rowh[upper] + 16
            mid = base + 11 * k
        pts = route(a, sa, oa, b, sb, ob, mid)
        cv.line(pts)
        da = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]); n = math.hypot(*da) or 1
        cd = next(c for c in S[name]["columns"] if c["name"] == f["cols"][0])
        uniq = [f["cols"]] in S[name]["unique"] or S[name]["pk"] == f["cols"]
        cv.crow(pts[0], (da[0] / n, da[1] / n), "zero_one" if uniq else "zero_many")
        db = (pts[-2][0] - pts[-1][0], pts[-2][1] - pts[-1][1]); n = math.hypot(*db) or 1
        cv.crow(pts[-1], (db[0] / n, db[1] / n), "one_one" if cd["notnull"] else "zero_one")
    figno = {t[0]: 4 + i for i, v in enumerate(SPECS.values()) for t in v[1] if not (v is not SPECS[list(SPECS)[i]])}
    ext = []
    for (name, col, row, cols) in tabs:
        for f in S[name]["fk"]:
            if (f["ref"] not in names or (f["ref"] in STUB.get(fname, {}) and name not in STUB[fname][f["ref"]])) and f["cols"][0] in cols:
                ext.append("%s.%s -> %s (Figure %d)" % (name, f["cols"][0], f["ref"], HOME[f["ref"]]))
    y = H - 124
    import textwrap
    leg = "Legend: PK primary key, FK foreign key, UQ unique column, * mandatory (NOT NULL) column. Notes under a table: composite or partial UNIQUE and named CHECK constraints (the other checks are in section 2.2). Columns shown: keys, status and business columns; all columns are in schema.dbml. Crow's foot: the foot is the FK side."
    if fname in STUB:
        leg += " " + ", ".join(STUB[fname]) + " belong to other figures and are repeated here with a few columns so that their child tables are connected."
    for k, l in enumerate(textwrap.wrap(leg, int(W / 5.6))):
        cv.text(30, y + 13 * k, l, size=7.2, ha="left")
    y += 13 * (k + 1) - 13
    if ext:
        txt = "References to tables in other figures: " + "; ".join(ext)
        import textwrap
        for i, l in enumerate(textwrap.wrap(txt, int(W / 5.7))[:9]):
            cv.text(30, y + 13 * (i + 1), l, size=7.0, ha="left", color="#444444")
    cv.save(os.path.join(HERE, fname + ".png"))
    return list(names)


alltabs = []
for fname, (title, tabs, notes) in SPECS.items():
    alltabs += build(fname, title, tabs, notes, OVER.get(fname))
print(len(alltabs), "tables drawn;", len(set(alltabs)), "distinct")
# DBML of the drawn tables (columns as in the figures; complete DBML of all tables: schema.dbml)
