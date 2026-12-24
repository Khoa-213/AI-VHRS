// Real Edge/Chromium DOM smoke test of the Manager screens in the Staff frame, with every API call answered by fixtures.
// No production data. Run after `npm run build`. Set TECH_BROWSER_PATH outside Windows; MANAGER_SHOTS=<dir> saves screenshots.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, writeFile, mkdtemp, mkdir } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { closeBrowserOnStop } from './close-browser-on-stop.mjs'

// Answering a request the page dropped while it navigated ("Invalid InterceptionId"), or one still pending when the browser
// closed at the end ("CDP timeout: Fetch.*"), is not a failure of the screen, so it must not stop the check (CI 2026-12-07).
const harmless = (e) => /Invalid InterceptionId|CDP timeout: Fetch\./.test(String(e?.message))
process.on('unhandledRejection', (e) => { if (!harmless(e)) throw e })
// An async WebSocket listener that rejects reaches Node as an uncaught exception, not as an unhandled rejection.
process.on('uncaughtException', (e) => { if (harmless(e)) return; console.error(e); process.exit(1) })

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const edge = [
  process.env.TECH_BROWSER_PATH,
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].filter(Boolean).find((p) => existsSync(p))
assert.ok(edge, 'Set TECH_BROWSER_PATH to an installed Chromium/Edge executable')
assert.ok(existsSync(join(root, 'dist/index.html')), 'Run npm run build first')
const shots = process.env.MANAGER_SHOTS
if (shots) await mkdir(shots, { recursive: true })
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-manager-browser-'))
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const now = new Date().toISOString()
const today = now.slice(0, 10)

// ---------- fixtures, shaped like the backend's answers ----------
const alert = (id, level, code, extra = {}) => ({
  id, robot_id: 1, robot_code: 'FR3-01', job_id: 291, run_id: 35, code, level,
  title_vi: 'Robot báo lỗi an toàn hoặc va chạm trong lúc di chuyển.', action_vi: 'BẤM NÚT E-STOP NGAY nếu robot chưa đứng yên, rồi gọi Manager.',
  estop_advised: level >= 4, details: null, occurrences: 2, raised_at: now, last_raised_at: now, emailed_at: now,
  acknowledged_by: null, acknowledged_at: null, resolved_by: null, resolved_at: null, resolution_note: null, ...extra,
})
const alerts = [alert(12, 4, 'CONTROLLER_SAFETY_FAULT'), alert(13, 2, 'CALIBRATION_OLD', { acknowledged_at: now, acknowledged_by: 4 })]
const status = [
  { robot_id: 1, robot_code: 'FR3-01', state: 'DANGER', headline_vi: 'BẤM NÚT E-STOP NGAY', level: 4, mode: 'REAL', connection_state: 'ONLINE', last_seen_at: now, seconds_since_seen: 3, controller_version: null, firmware_version: null, sdk_version: null, agent_version: '0.1.0', job_id: 291, job_status: 'PAUSED', open_run: { id: 1, run_id: 'r1', job_id: 291, robot_id: 1, mode: 'REAL', dry_run: false, started_at: now, ended_at: null, result: null, completed_strokes: 12, total_strokes: 34, plan_digest: null, authorized_by: null, authorized_at: null, agent_version: null, robot_info: null, summary: null }, open_alerts: alerts, calibration_age_minutes: 95 },
  { robot_id: 2, robot_code: 'FR3-02', state: 'OFFLINE', headline_vi: 'Mất kết nối máy trạm', level: 1, mode: null, connection_state: 'OFFLINE', last_seen_at: null, seconds_since_seen: null, controller_version: null, firmware_version: null, sdk_version: null, agent_version: null, job_id: null, job_status: null, open_run: null, open_alerts: [], calibration_age_minutes: null },
]
const page = (items, extra = {}) => ({ items, total: items.length, page: 1, page_size: 50, ...extra })
const work = [1, 2, 3].map((i) => ({ id: 100 + i, code: `VHRS-T${i}`, order_type: 'OT3_TEMPLATE', order_status: i === 1 ? 'SUBMITTED' : 'CONFIRMED', quantity: 1, total_amount: 120000, created_at: now, submitted_at: now, updated_at: now, customer_name: 'Khách thử', assigned_staff_id: i === 1 ? null : 3, title: null, eta: today }))
const review = (id, hidden) => ({ id, order_id: 104, order_code: 'VHRS-T4', customer_name: 'Nguyễn V. A.', rating: hidden ? 1 : 5, comment: hidden ? 'Nội dung vi phạm' : 'Chữ đẹp, giao nhanh.', photos: [], hidden, hidden_at: hidden ? now : null, created_at: now, updated_at: now, editable_until: now })
let meRole = 'MANAGER'

// Two orders waiting to be scheduled, each with its own words and its own paper, pen and ink: the schedule must show the
// one that is open, never the one before it (owner 2026-12-08).
const toBook = {
  201: { paper: 11, pen: 21, ink: 31, text: 'Chúc mừng sinh nhật mẹ' },
  202: { paper: 12, pen: 22, ink: 32, text: 'Cảm ơn thầy cô' },
}
const bookOrder = (id) => ({ id, code: `VHRS-B${id}`, customer_name: 'Khách thử', assigned_staff_id: 3, order_type: 'OT3_TEMPLATE', order_status: 'CONFIRMED', quantity: 2, char_count: toBook[id].text.length, paper_type_id: toBook[id].paper, pen_type_id: toBook[id].pen, ink_color_id: toBook[id].ink, note: null, warnings: [], inputs: [{ id: id * 10, kind: 'TEXT_CONTENT', sort_order: 0, text_content: toBook[id].text, template_id: null, font_size_mm: null, alignment: null }], created_at: now, submitted_at: now })
const catalogPapers = [{ id: 11, code: 'PAP-A4-001', name: 'Giấy dó A4', gsm: 90, surface: 'MATTE', size: 'A4', unit_price: '5000' }, { id: 12, code: 'PAP-A5-001', name: 'Giấy kem A5', gsm: 120, surface: 'MATTE', size: 'A5', unit_price: '4000' }]
const catalogPens = [{ id: 21, code: 'PEN-GEL-001', name: 'Bút gel 0.5', category: 'GEL', stroke_width_mm: '0.5', surcharge: '0' }, { id: 22, code: 'PEN-FTN-001', name: 'Bút máy 0.8', category: 'FOUNTAIN', stroke_width_mm: '0.8', surcharge: '0' }]
const catalogInks = { 21: [{ id: 31, pen_type_id: 21, name: 'Mực đen', hex_code: '#111111', unit_price: '0' }], 22: [{ id: 32, pen_type_id: 22, name: 'Mực xanh', hex_code: '#1d4ed8', unit_price: '0' }] }

// The next working day (Mon to Fri, UTC+7) at a time of the workshop's clock: a booked job, and a busy robot (owner 2026-12-24).
const bookedDay = (() => { const d = new Date(Date.now() + 7 * 3600e3 + 86400e3); while ([0, 6].includes(d.getUTCDay())) d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().slice(0, 10) })()
const shopTime = (hm) => new Date(`${bookedDay}T${hm}:00+07:00`).toISOString()
const technicians = [{ id: 5, full_name: 'Kỹ thuật viên A', email: 't@example.test', active_jobs: 1, robots: [
  { id: 1, code: 'FR3-01', status: 'AVAILABLE', supported_pen_categories: null },
  { id: 2, code: 'FR3-02', status: 'AVAILABLE', supported_pen_categories: ['FOUNTAIN'] },
  { id: 3, code: 'FR3-03', status: 'MAINTENANCE', supported_pen_categories: null },
  { id: 4, code: 'FR3-04', status: 'AVAILABLE', supported_pen_categories: ['GEL'] },
] }]

function answer(method, path, search) {
  if (path === '/me') return { id: 4, email: 'manager@example.test', full_name: 'Manager Thử', role: meRole, status: 'ACTIVE', addresses: [], created_at: now }
  if (path === '/manager/dashboard') return {
    date: today, orders_by_status: { CONFIRMED: 31, ACCEPTED: 7, SUBMITTED: 4, AWAITING_DEPOSIT: 4, DELIVERING: 1, AWAITING_FINAL_PAYMENT: 1 },
    jobs_today: [{ job_id: 291, order_id: 101, order_code: 'VHRS-T1', robot_id: 1, robot_code: 'FR3-01', technician_id: 5, status: 'SCHEDULED', slot_start: now, slot_end: now, is_rewrite: false }],
    jobs_next_7_days: 4,
    late_orders: [{ order_id: 102, code: 'VHRS-T2', status: 'CONFIRMED', eta: '2026-10-24', days_late: 19, assigned_staff_id: 3 }],
    due_in_2_days: [{ order_id: 103, code: 'VHRS-T3', status: 'CONFIRMED', eta: today, assigned_staff_id: 3 }],
    low_stock: [{ kind: 'PAPER', id: 1, name: 'Giấy dó A4', stock_qty: 4 }, { kind: 'INK', id: 2, name: 'Mực đen', stock_qty: 0 }],
    pending: { unclaimed_orders: 1, price_adjustments: 1, orders_to_schedule: 2, open_incidents: 1, refunds_to_confirm: 0 },
  }
  if (path === '/manager/reports') return {
    from: '2026-10-14', to: today, group: search.get('group') || 'day',
    revenue: { series: [{ bucket: '2026-10-19', received: 104400, refunded: 0, payments: 10, net: 104400 }, { bucket: '2026-11-02', received: 15500, refunded: 4200, payments: 2, net: 11300 }], received: 119900, refunded: 4200, net: 115700 },
    output_by_type: [{ order_type: 'OT3_TEMPLATE', orders: 3, quantity: 5, total_amount: 360000 }],
    rates: { submitted: 58, rejected: 2, reject_rate: 0.0345, jobs_written: 2, rewrites: 0, rewrite_rate: 0 },
    robots: [{ robot_id: 1, robot_code: 'FR3-01', jobs_written: 2, writing_minutes: 16, incidents: 0 }],
    late_completed: { count: 1, of_completed: 3, late_rate: 0.3333, orders: [{ order_id: 104, code: 'VHRS-T4', eta: '2026-10-20', completed_on: '2026-10-22', days_late: 2, eta_postponed_days: 0 }] },
  }
  if (path === '/manager/robot-status') return status
  if (/^\/manager\/robots\/\d+\/health$/.test(path)) return { robot: status[0], since: now, runs_by_result: { DONE: 6, STOPPED: 12, FAULT: 4 }, runs_by_mode: { REAL: 22 }, run_seconds: 10214.9, safety_stops: 14, alerts_by_level: { 4: 6, 2: 3 }, in_band_pct_avg: null, open_incidents: 1, unresolved_red: 1 }
  if (path === '/manager/alerts') return page(alerts)
  if (/^\/manager\/alerts\/\d+\/(ack|resolve)$/.test(path)) return { ...alerts[0], acknowledged_at: now, resolved_at: path.endsWith('resolve') ? now : null }
  if (path === '/manager/alert-catalog') return [
    { code: 'CONTROLLER_SAFETY_FAULT', level: 4, title_vi: 'Robot báo lỗi an toàn.', action_vi: 'BẤM NÚT E-STOP NGAY.', estop_advised: true, notify_roles: ['TECHNICAL_STAFF', 'MANAGER'], send_email: true, threshold: null, is_active: true, updated_at: now },
    { code: 'CALIBRATION_OLD', level: 2, title_vi: 'Hiệu chuẩn đã cũ.', action_vi: 'Hiệu chuẩn lại trước khi viết.', estop_advised: false, notify_roles: ['TECHNICAL_STAFF'], send_email: false, threshold: null, is_active: true, updated_at: now },
  ]
  if (/^\/manager\/alert-catalog\/[A-Z_]+$/.test(path)) return {}
  // Saved paper positions of the robot (0036): A5 measured, A4 not; retiring it empties the list.
  if (path === '/manager/robots/1/paper-positions') return { robot_id: 1, robot_code: 'FR3-01', size_tolerance_mm: 10,
    positions: retired ? [] : [{ id: 9, robot_id: 1, paper_size: 'A5', width_mm: 148, height_mm: 210, paper_type_id: null, paper_code: '', paper_name: '', probe_points: [{}, {}, {}, {}], frame_transform: null, has_motion: false, note: 'Cữ trái', is_active: true, measured_by: 5, measured_by_name: 'Kỹ thuật viên A', created_at: now, retired_at: null, retired_by_name: '' }],
    papers: [{ id: 3, code: 'A5', name: 'Giấy mỹ thuật A5', size: 'A5', width_mm: 148, height_mm: 210, has_position: !retired }, { id: 4, code: 'A4', name: 'Giấy trơn A4', size: 'A4', width_mm: 210, height_mm: 297, has_position: false }],
    sizes: [{ size: 'A4', width_mm: 210, height_mm: 297, has_position: false, papers: ['Giấy trơn A4'] }, { size: 'A5', width_mm: 148, height_mm: 210, has_position: !retired, papers: ['Giấy mỹ thuật A5'] }, { size: 'A6', width_mm: 105, height_mm: 148, has_position: false, papers: [] }] }
  if (path === '/manager/paper-positions/9/retire') { retired = true; return {} }
  // The robot log (main 8006b5f): the robots page lists the runs from here, each with "Process check" for its job.
  if (path === '/manager/robot-activity') return { since: '2026-11-24', until: '2026-11-30', summary: { real: { write_runs: 1, strokes_written: 34, write_seconds: 600, dry_runs: 0, pen_moves: 2, refused: 0, faults: 0 }, by_day: [] }, items: [{ key: 'run-38', kind: 'WRITE', at: now, ended_at: now, duration_s: 600, robot_id: 1, robot_code: 'FR3-01', job_id: 291, order_code: 'VHRS-T1', mode: 'REAL', result: 'DONE', completed_strokes: 34, total_strokes: 34, reason: null, by: null, corner: null, distance_mm: null, backfilled: false }], total: 1, page: 1, page_size: 10 }
  if (path === '/manager/runs') return page([{ id: 38, run_id: 'r38', job_id: 291, robot_id: 1, mode: 'REAL', dry_run: false, started_at: now, ended_at: now, result: 'DONE', completed_strokes: 34, total_strokes: 34, plan_digest: null, authorized_by: null, authorized_at: null, agent_version: null, robot_info: null, summary: null }])
  if (/^\/manager\/jobs\/\d+\/compliance$/.test(path)) return { job_id: 291, order_code: 'VHRS-T1', robot_code: 'FR3-01', job_status: 'PAUSED', steps: [{ key: 'package', label_vi: 'Gói job khớp mã hash', status: 'PASS', at: now, detail: null }, { key: 'dry_run', label_vi: 'Chạy thử pen-up', status: 'FAIL', at: null, detail: 'Có lần viết thật mà chưa có chạy thử' }], exceptions: ['Có lần viết thật mà chưa có chạy thử'], followed_process: false }
  if (/^\/manager\/jobs\/\d+\/events$/.test(path)) return page([{ id: 1, job_id: 291, event_type: 'DOWNLOADED', actor_id: 5, incident_id: null, stroke_index: null, force_summary: null, payload: null, occurred_at: now }, { id: 2, job_id: 291, event_type: 'PAUSE', actor_id: 5, incident_id: null, stroke_index: 12, force_summary: null, payload: null, occurred_at: now }])
  if (/^\/manager\/jobs\/\d+\/quality$/.test(path)) return [{ id: 7, photo_id: 3, job_id: 291, page: 1, method: 'contour', verdict: 'NEEDS_REVIEW', metrics: {}, overlay_url: null, created_at: now, advisory: 'Ngưỡng mặc định chưa kiểm chứng.' }]
  // Job 292: writing, 1 of 2 copies reported, and a run the workstation left open (nobody is executing it).
  if (path === '/manager/jobs/292') return { id: 292, order_id: 102, order_code: 'VHRS-T2', robot_id: 1, robot_code: 'FR3-01', technician_id: 5, technician_name: 'Kỹ thuật viên A', status: 'WRITING', is_rewrite: false, slot_start: now, slot_end: now, estimated_duration_min: 40, package_hash: null, progress_pct: 100, downloaded_at: now, started_at: now, finished_at: null, simulation_passed: true, quantity: 2, copies_written: 1, open_run: { run_id: 'r39', mode: 'REAL', dry_run: false, started_at: now, orphan: true } }
  if (path === '/manager/jobs/292/finish-override' || path === '/manager/runs/r39/close-orphan') return {}
  // Job 293: failed after taking 4 sheets, not settled yet (stock audit K1).
  if (path === '/manager/jobs/293') return { id: 293, order_id: 103, order_code: 'VHRS-T3', robot_id: 1, robot_code: 'FR3-01', technician_id: 5, technician_name: 'Kỹ thuật viên A', status: 'FAILED', is_rewrite: false, slot_start: now, slot_end: now, estimated_duration_min: 40, package_hash: null, progress_pct: 20, downloaded_at: now, started_at: now, finished_at: null, simulation_passed: true, quantity: 1, copies_written: 0, open_run: null, paper_held: settled ? 1 : 4, can_settle_stock: !settled }
  if (path === '/manager/jobs/293/stock/settle') { settled = true; return { job_id: 293, held: 4, waste: 1, returned: 3 } }
  // Job 291: paused, its technician cannot carry on; the Manager ends it as failed (audit TP-06).
  if (path === '/manager/jobs/291/fail') { failed291 = true; return { id: 9, job_id: 291, robot_id: 1, reported_by: 1, type: 'OTHER', description: 'Quản lý tiếp quản', photo_urls: [], robot_status_after: null, resolved_at: null, created_at: now } }
  if (/^\/manager\/jobs\/\d+$/.test(path)) return { id: 291, order_id: 101, order_code: 'VHRS-T1', robot_id: 1, robot_code: 'FR3-01', technician_id: 5, technician_name: 'Kỹ thuật viên A', status: failed291 ? 'FAILED' : 'PAUSED', is_rewrite: false, slot_start: now, slot_end: now, estimated_duration_min: 40, package_hash: null, progress_pct: 35, downloaded_at: now, started_at: now, finished_at: null, simulation_passed: true }
  if (path === '/manager/incidents') return page([{ id: 3, job_id: 291, robot_id: 1, reported_by: 5, type: 'ROBOT', description: 'Cánh tay dừng giữa chừng.', robot_status_after: 'MAINTENANCE', resolved_by: null, resolved_at: null, resolution_note: null, created_at: now }])
  if (/^\/manager\/incidents\/\d+\/resolve$/.test(path)) return {}
  if (path === '/manager/reviews') return page(search.get('hidden') === 'true' ? [review(9, true)] : [review(8, false), review(9, true)], { page_size: 20 })
  if (/^\/manager\/reviews\/\d+\/(hide|unhide)$/.test(path)) return review(8, path.endsWith('hide') && !path.endsWith('unhide'))
  if (/^\/workshop\/orders\/20[12]$/.test(path)) return bookOrder(Number(path.split('/').pop()))
  if (/^\/workshop\/orders\/20[12]\/jobs$/.test(path)) return []
  if (/^\/workshop\/orders\/20[12]\/customer-sketch$/.test(path)) return null
  if (path === '/catalog/papers') return catalogPapers
  if (path === '/catalog/pens') return catalogPens
  if (/^\/catalog\/pens\/\d+\/inks$/.test(path)) return catalogInks[path.split('/')[3]] ?? []
  if (path === '/workshop/orders') return { items: work, total: work.length, page: 1, page_size: 100 }
  if (path === '/manager/staff') return [{ id: 3, full_name: 'Nhân viên A', email: 'a@example.test', open_orders: 3 }, { id: 6, full_name: 'Nhân viên B', email: 'b@example.test', open_orders: 0 }]
  if (path === '/manager/quotations/pending-approval') return page([{ id: 9, order_id: 101, version: 2, sketch_id: 1, status: 'DRAFT', adjustment_status: 'PENDING_MANAGER', line_items: [], options: [], chosen_option: null, char_count: 40, quantity: 1, complexity: 'SIMPLE', computed_total: '100000', adjusted_total: '130000', adjustment_pct: '30', adjustment_reason: 'Giấy đặc biệt', final_total: '130000', min_deposit_pct: '50', eta: null, sent_at: null, valid_until: null, customer_note: null, created_at: now }])
  if (path === '/manager/schedule/queue') return page([201, 202].map((id) => ({ order_id: id, code: `VHRS-B${id}`, customer_name: id === 202 ? 'Đặng Hoàng Anh' : 'Khách thử', order_type: 'OT3_TEMPLATE', quantity: 2, copies: id === 201 ? 1 : 2, eta: today, production_status: 'PENDING_SCHEDULE', confirmed_at: now, duration_min: 21 })))
  if (path === '/manager/schedule/config') return { working_hours: { days: [1, 2, 3, 4, 5], start: '08:00', end: '17:00', utc_offset_min: 420 }, eta_buffer_days: 2, lead_min: 30, slot_step_min: 15 }
  if (path === '/manager/technicians') return technicians
  if (/^\/manager\/orders\/\d+\/schedule-suggestion$/.test(path)) return { order_id: Number(path.split('/')[3]), duration_min: 21, writing_sec_per_copy: 30, quantity: 2, copies: 2, eta: null, pen_category: 'GEL', stock_warnings: [], suggestions: [{ robot_id: 4, robot_code: 'FR3-04', is_simulated: false, technician_id: 5, technician_name: 'Kỹ thuật viên A', slot_start: shopTime('11:00'), slot_end: shopTime('11:21'), finish_by: bookedDay, eta_risk: false }] }
  if (path === '/workshop/refunds') return { refunds: [], orphans: [] }
  if (/^\/manager\/(papers|pens|inks|compatibility|templates|styles|robots|pricing-config\/versions)$/.test(path)) return []
  if (path.endsWith('/notifications')) return { items: bell, unread_count: bell.length, next_before_id: null }
  if (/\/notifications\/\d+\/read$/.test(path)) return { ...bell.find((n) => path.includes(`/${n.id}/`)), is_read: true, read_at: now }
  if (path.endsWith('/unread-count')) return { unread: 0, unread_count: 0 }
  if (path.includes('conversations')) return { items: [] }
  // The schedule is enforced (2026-12-23): a slot that passed, and a job that runs over after an early start.
  if (path === '/manager/jobs') return page([
    { id: 311, order_code: 'VHRS-MISS', status: 'SCHEDULED', slot_state: 'MISSED', expected_end: now },
    { id: 312, order_code: 'VHRS-OVER', status: 'WRITING', slot_state: 'OVERRUN', expected_end: new Date(Date.now() + 3600e3).toISOString(), start_exception: { reason: 'Khách cần gấp' } },
    { id: 313, order_id: 202, order_code: 'VHRS-NEXT', status: 'SCHEDULED', slot_state: 'WAITING', slot_start: shopTime('09:00'), slot_end: shopTime('09:40'), expected_end: shopTime('09:40'), pen_category: 'GEL', order_eta: '2099-01-05' },
  ].map((j) => ({ order_id: j.id, robot_id: 1, robot_code: 'FR3-01', technician_id: 5, technician_name: 'Kỹ thuật viên A', is_rewrite: false, slot_start: now, slot_end: now, estimated_duration_min: 40, ...j })))
  return { items: [], total: 0, page: 1, page_size: 50 }
}

const server = createServer(async (req, res) => {
  try {
    const path = new URL(req.url, 'http://localhost').pathname
    const target = path.startsWith('/assets/') ? join(root, 'dist', path) : join(root, 'dist/index.html')
    assert.ok(resolve(target).startsWith(resolve(root, 'dist')))
    res.setHeader('Content-Type', ({ '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml' })[extname(target)] || 'text/html')
    res.end(await readFile(target))
  } catch { res.statusCode = 404; res.end() }
})
await new Promise((r) => server.listen(0, '127.0.0.1', r))
const port = server.address().port
let browser, ws
const errors = []
let settled = false          // job 293's paper
let retired = false          // robot 1's saved A5 position
let failed291 = false        // job 291 ended by the Manager
let bell = []                // what the notification bell lists
const calls = []

try {
  browser = spawn(edge, ['--headless=new', '--no-sandbox', '--disable-extensions', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--remote-debugging-port=0', `--user-data-dir=${scratch}`, 'about:blank'], { windowsHide: true, stdio: 'ignore' })
  closeBrowserOnStop(browser)
  let debugPort
  for (let n = 0; n < 600; n++) { try { debugPort = Number((await readFile(join(scratch, 'DevToolsActivePort'), 'utf8')).split('\n')[0]); break } catch { await sleep(100) } }
  assert.ok(debugPort, 'Browser did not expose a debugging port')
  const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json()
  ws = new WebSocket(targets.find((v) => v.type === 'page').webSocketDebuggerUrl)
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j })
  let nextId = 0
  const pending = new Map()
  const command = (method, params = {}) => new Promise((r, j) => { const id = ++nextId; const timer = setTimeout(() => { pending.delete(id); j(new Error('CDP timeout: ' + method)) }, 20000); pending.set(id, { method, resolve: (v) => { clearTimeout(timer); r(v) }, reject: (e) => { clearTimeout(timer); j(e) } }); ws.send(JSON.stringify({ id, method, params })) })
  const headers = (mime, extra = []) => [{ name: 'Content-Type', value: mime }, { name: 'Access-Control-Allow-Origin', value: '*' }, { name: 'Access-Control-Allow-Headers', value: '*' }, { name: 'Access-Control-Allow-Methods', value: 'GET,POST,PATCH,PUT,DELETE,OPTIONS' }, { name: 'Access-Control-Expose-Headers', value: 'Content-Disposition' }, ...extra]
  const fulfill = (id, data, code = 200, mime = 'application/json', extra = []) => command('Fetch.fulfillRequest', { requestId: id, responseCode: code, responseHeaders: headers(mime, extra), body: (Buffer.isBuffer(data) ? data : Buffer.from(JSON.stringify(data))).toString('base64') })

  ws.onmessage = async (message) => {
    const msg = JSON.parse(message.data)
    if (msg.id) { const p = pending.get(msg.id); pending.delete(msg.id); if (p) {
      // Route changes can cancel a paused request before its fixture response arrives.
      if (p.method.startsWith('Fetch.') && msg.error?.message === 'Invalid InterceptionId.') p.resolve({})
      else if (msg.error) p.reject(new Error(JSON.stringify(msg.error)))
      else p.resolve(msg.result)
    } return }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text)
    if (msg.method !== 'Fetch.requestPaused') return
    const { requestId, request } = msg.params
    const u = new URL(request.url)
    if (u.hostname === '127.0.0.1') return void command('Fetch.continueRequest', { requestId })
    if (request.method === 'OPTIONS') return void fulfill(requestId, {})
    const path = u.pathname.replace(/^.*\/api\/v1/, '')
    calls.push(`${request.method} ${path}${u.search}`)
    try {
      if (path.endsWith('/stream')) return void fulfill(requestId, Buffer.from('event: ready\ndata: {"unread_count":0}\n\n'), 200, 'text/event-stream')
      if (path === '/manager/reports/export') {
        const pdf = u.searchParams.get('format') === 'pdf'
        return void fulfill(requestId, Buffer.from('fixture'), 200, pdf ? 'application/pdf' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', [{ name: 'Content-Disposition', value: `attachment; filename="bao-cao_fixture.${pdf ? 'pdf' : 'xlsx'}"` }])
      }
      if (path === '/manager/reports' && u.searchParams.get('from') > u.searchParams.get('to')) return void fulfill(requestId, { error: { code: 'INVALID_PERIOD', message: 'x', details: null } }, 422)
      // /workshop/queue-counts as the backend answers it (2026-11-28). The catch-all below would answer 200 with another
      // shape, which made the Staff home crash here although the real app does not.
      if (path === '/workshop/queue-counts') return void fulfill(requestId, { pool: 0, mine: {} })
      await fulfill(requestId, answer(request.method, path, u.searchParams))
    } catch (e) { errors.push(e.message); await fulfill(requestId, { error: { code: 'TEST_ERROR', message: e.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  // The export checks really download their fixture files: keep them out of the person's Downloads folder.
  await command('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: scratch })
  const asRole = (role) => command('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.setItem('aivhrs-auth',JSON.stringify({access:'test-only',refresh:'test-only'}));localStorage.setItem('aivhrs-user',JSON.stringify({id:4,name:'Manager Thử',role:'staff',apiRole:'${role}'}));if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');` })
  let script = (await asRole('MANAGER')).identifier
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 150; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}\n${(await evaluate('document.body.innerText')).slice(0, 500)}`) }
  const go = async (route, ready = '.ws-manager .hd h1') => { await command('Page.navigate', { url: `http://127.0.0.1:${port}${route}` }); await wait(`!!document.querySelector(${JSON.stringify(ready)})`, `${route} ready`) }
  const shot = async (name) => {
    if (!shots) return
    await sleep(250)
    const { data } = await command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true })
    await writeFile(join(shots, `${name}.png`), Buffer.from(data, 'base64'))
  }
  const setInput = (selector, value) => evaluate(`(()=>{const i=document.querySelector(${JSON.stringify(selector)});const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;set.call(i,${JSON.stringify(value)});i.dispatchEvent(new Event('input',{bubbles:true}))})()`)

  // The order being booked is read over the schedule (owner 2026-12-08): "View details" on the title row, only once an
  // order is open, opens a popup with what the customer sent and its paper, pen and ink; it follows the order that is open.
  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  await go('/staff/schedule', '.wk-list')
  // Only the copies that failed QC are written again (2026-12-22): the row says how many; a whole order says nothing more.
  await wait(`!!document.querySelector('.wk-list a[href="/staff/schedule/201"]')`, 'Orders in the queue')
  await wait(`document.querySelectorAll('.wk-jobs .wk-job').length===3`, 'Booked jobs')
  const [missed, over] = await evaluate(`[...document.querySelectorAll('.wk-jobs .wk-job')].map((x)=>x.textContent)`)
  assert.match(missed, /Slot missed/, 'A missed slot asks for a new booking')
  assert.match(over, /Over its time[\s\S]*Khách cần gấp/, 'A job running over says so, with why it started off schedule')
  await shot('schedule-slots')
  assert.match(await evaluate(`document.querySelector('.wk-list a[href="/staff/schedule/201"]').textContent`), /× 2 · \D*1\D+2/)
  assert.doesNotMatch(await evaluate(`document.querySelector('.wk-list a[href="/staff/schedule/202"]').textContent`), /× 2 ·/)
  assert.equal(await evaluate(`!!document.querySelector('.sd-brief-open')`), false, 'No "View details" before an order is picked')
  for (const [id, other] of [[201, 202], [202, 201]]) {
    const want = { paper: catalogPapers.find((p) => p.id === toBook[id].paper), pen: catalogPens.find((p) => p.id === toBook[id].pen), ink: catalogInks[toBook[id].pen][0] }
    const not = { paper: catalogPapers.find((p) => p.id === toBook[other].paper), pen: catalogPens.find((p) => p.id === toBook[other].pen), ink: catalogInks[toBook[other].pen][0] }
    // Picked in the queue, as the Manager does: the page is not loaded again.
    await wait(`!!document.querySelector('.wk-list a[href="/staff/schedule/${id}"]')`, `Order ${id} in the queue`)
    await evaluate(`document.querySelector('.wk-list a[href="/staff/schedule/${id}"]').click()`)
    await wait(`location.pathname==='/staff/schedule/${id}'`, `Order ${id} opened in place`)
    assert.equal(await evaluate(`document.querySelectorAll('.sd-brief, .wk-order .wk-specs').length`), 0, `Details of order ${id} stay closed until asked for`)
    await wait(`!!document.querySelector('.hd .staff-page-actions .sd-brief-open')`, `"View details" on the title row for ${id}`)
    await evaluate(`document.querySelector('.sd-brief-open').click()`)
    await wait(`document.querySelector('dialog.sd-brief[open] .wk-specs')?.innerText.includes(${JSON.stringify(want.ink.name)})`, `Popup of order ${id}`)
    assert.equal(await evaluate(`document.querySelectorAll('dialog.sd-brief').length`), 1, `One popup for ${id}`)
    assert.ok((await evaluate(`document.querySelector('.sd-brief-head h2').textContent`)).includes(`VHRS-B${id}`), `The popup names order ${id}`)
    const specs = await evaluate(`document.querySelector('.sd-brief .wk-specs').innerText`)
    const content = await evaluate(`document.querySelector('.sd-brief .wk-content').innerText`)
    for (const v of [want.paper.name, `${want.paper.gsm} gsm`, want.paper.size, want.pen.name, `${Number(want.pen.stroke_width_mm)} mm`, want.ink.name]) assert.ok(specs.includes(v), `Order ${id} shows ${v}`)
    for (const v of [not.paper.name, not.pen.name, not.ink.name]) assert.ok(!specs.includes(v), `Order ${id} does not show order ${other}'s ${v}`)
    assert.ok(content.includes(toBook[id].text) && !content.includes(toBook[other].text), `Order ${id} shows its own words`)
    assert.equal(await evaluate(`document.querySelector('.sd-brief .wk-link')?.getAttribute('href')`), `/staff/review/${id}`, 'The full order is one link away')
    await shot(`schedule-order-${id}`)
    // Closed with its button (the first order) or with Escape (the second).
    if (id === 201) await evaluate(`document.querySelector('.sd-brief-x').click()`)
    else await evaluate(`document.querySelector('dialog.sd-brief').dispatchEvent(new Event('cancel')),document.querySelector('dialog.sd-brief').close()`)
    await wait(`!document.querySelector('dialog.sd-brief')`, `Popup of ${id} closed`)
  }

  // The queue has a search box (owner 2026-12-08): code or customer, every word typed, Vietnamese marks optional.
  const typeSearch = async (v) => { await evaluate(`(()=>{const i=document.querySelector('.wk-list .sd-search input');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,${JSON.stringify(v)});i.dispatchEvent(new Event('input',{bubbles:true}))})()`); await sleep(50) }
  const listed = () => evaluate(`[...document.querySelectorAll('.wk-list a.wk-item b')].map((b)=>b.textContent)`)
  await typeSearch('dang hoang')
  assert.deepEqual(await listed(), ['VHRS-B202'], 'Customer found without the marks')
  await typeSearch('b201')
  assert.deepEqual(await listed(), ['VHRS-B201'], 'Order found by its code, any case')
  await typeSearch('zzz')
  assert.deepEqual(await listed(), [], 'Nothing matches')
  assert.ok((await evaluate(`document.querySelector('.wk-list [role=status]')?.textContent||''`)).includes('zzz'), 'The list says nothing matches')
  await evaluate(`document.querySelector('.wk-list .sd-search .ol-clear').click()`)
  await wait(`document.querySelectorAll('.wk-list a.wk-item').length===2`, 'Clearing the search shows the whole queue')
  await shot('schedule-search')

  // Which robot is free (owner 2026-12-24): told in the list for the time chosen, before the button, when booking and when moving.
  const pick = (scope) => evaluate(`[...document.querySelectorAll('${scope} select[name=robot] option')].map((o)=>[o.textContent,o.disabled])`)
  await evaluate(`document.querySelector('.wk-list a[href="/staff/schedule/201"]').click()`)
  await wait(`!!document.querySelector('.wc-sug')`, 'Suggestion of order 201')
  await evaluate(`document.querySelector('.wc-sug').click()`)
  await wait(`!!document.querySelector('.wc-dialog .wc-verdict.ok')`, 'A free time can be booked')
  const free = Object.fromEntries((await pick('.wc-dialog')).map(([x, off]) => [x.split(' · ')[0], [x, off]]))
  assert.deepEqual([free['FR3-01'], free['FR3-04']], [['FR3-01 · Free', false], ['FR3-04 · Free', false]])
  assert.match(free['FR3-02'][0], /Does not take this pen/)
  assert.ok(free['FR3-02'][1] && free['FR3-03'][1], 'A robot for another pen, or in maintenance, cannot be picked')
  await setInput('.wc-dialog input[type=time]', '09:15')
  await wait(`[...document.querySelectorAll('.wc-dialog select[name=robot] option')].some((o)=>o.disabled&&o.textContent==='FR3-01 · Busy with VHRS-NEXT until 09:40')`, 'The busy robot names its order and when it is free')
  assert.equal(await evaluate(`document.querySelector('.wc-dialog .wc-actions .vh-btn--primary').disabled`), true, 'A clash cannot be booked')
  await shot('schedule-robot-busy')
  await evaluate(`document.querySelector('.wc-dialog .wc-actions .vh-btn--ghost').click()`)

  // A booked job on the calendar opens with its times (owner 2026-12-24).
  await go('/staff/schedule', '.wc-grid')
  const weekOf = (d) => { const x = new Date(d + 'T00:00:00Z'); return Math.floor((x.getTime() / 86400e3 + 3) / 7) }
  await wait(`document.querySelectorAll('.wk-jobs .wk-job').length===3`, 'Booked jobs again')
  if (weekOf(bookedDay) !== weekOf(new Date(Date.now() + 7 * 3600e3).toISOString().slice(0, 10)) && !(await evaluate(`[...document.querySelectorAll('button.wc-ev')].some((b)=>b.textContent.includes('VHRS-NEXT'))`))) await evaluate(`document.querySelectorAll('.wc-nav button')[1].click()`)
  await wait(`[...document.querySelectorAll('button.wc-ev')].some((b)=>b.textContent.includes('VHRS-NEXT'))`, 'The booked job is on the calendar')
  await evaluate(`[...document.querySelectorAll('button.wc-ev')].find((b)=>b.textContent.includes('VHRS-NEXT')).click()`)
  await wait(`!!document.querySelector('dialog.sd-brief[open] .sd-slot-times') && !!document.querySelector('.sd-brief .wk-specs')`, 'Its details open')
  const slot = await evaluate(`document.querySelector('.sd-slot').innerText`)
  for (const v of ['Start', '09:00', 'End time', '09:40', '40 min', 'Kỹ thuật viên A', 'FR3-01']) assert.ok(slot.includes(v), `The booked slot shows ${v}`)
  await shot('schedule-booked-details')
  await evaluate(`document.querySelector('.sd-brief-x').click()`)

  // Moving a missed job opens on the first free time; a time already taken is refused before it is sent.
  await evaluate(`document.querySelector('.wk-jobs .wk-job .wk-inline .vh-link').click()`)
  await wait(`!!document.querySelector('.wk-moveform .wc-verdict.ok:not([hidden])')`, 'The missed job opens on a free time')
  await setInput('.wk-moveform input[type=date]', bookedDay)
  await setInput('.wk-moveform .wk-grow input', 'Lỡ lịch')
  await setInput('.wk-moveform input[type=time]', '09:15')
  await wait(`!!document.querySelector('.wk-moveform .wc-verdict.bad')`, 'A taken time is refused')
  const send = `document.querySelector('.wk-moveform .vh-btn--primary')`
  assert.equal(await evaluate(`${send}.disabled`), true, 'A clash cannot be sent')
  await evaluate(`document.querySelector('.wk-moveform').scrollIntoView({ block: 'center' })`)
  assert.ok(await evaluate(`document.querySelector('.wk-moveform').offsetHeight`) < 480, 'The move form has no stretched rows')
  await shot('schedule-move')
  await setInput('.wk-moveform input[type=time]', '13:00')
  await wait(`!${send}.disabled`, 'A free time can be sent')
  await evaluate(`${send}.click()`)
  await sleep(300)
  assert.ok(calls.some((x) => x.startsWith('POST /manager/jobs/311/reschedule')), 'The move is sent')

  const routes = [
    ['/staff', '.staff-kpis'],
    ['/staff/reports', '.mgr-table'],
    ['/staff/robots', '.mgr-robot'],
    ['/staff/reviews', '.mgr-alert'],
    ['/staff/approvals', '.ws-manager .panel'],
    ['/staff/schedule', '.ws-manager .main2'],
    ['/staff/catalog', '.ws-manager .main2'],
    ['/staff/pricing', '.ws-manager .main2'],
    ['/staff/refunds', '.ws-manager .main2'],
    ['/staff/review', '.ws-manager .main2'],
  ]
  for (const theme of ['light', 'dark']) for (const lang of ['vi', 'ja', 'en']) for (const width of [1440, 768, 360]) {
    await command('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: width < 500 })
    await go('/staff')
    await evaluate(`localStorage.setItem('aivhrs-theme','${theme}');localStorage.setItem('aivhrs-lang','${lang}')`)
    for (const [route, ready] of routes) {
      await go(route, ready)
      assert.equal(await evaluate(`document.documentElement.getAttribute('data-theme')`), theme, 'Shared appearance preference')
      assert.ok(await evaluate(`!!document.querySelector('.staff-sidebar .staff-nav a.on[aria-current=page]')`), `Active sidebar item on ${route}`)
      assert.equal(await evaluate(`document.querySelectorAll('.staff-sidebar .staff-nav a').length`), 12, 'Manager destinations in the sidebar (Home page photos added 2026-12-08)')
      if (route !== '/staff') assert.equal(await evaluate(`document.querySelector('.staff-back')?.getAttribute('href')`), '/staff', `Back link on ${route}`)
      assert.ok(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'), `No horizontal overflow: ${route} ${theme} ${lang} ${width}`)
      assert.equal(await evaluate(`/\\b(mgr|adm|err|os|js|rb|td)\\.[a-zA-Z]+\\.?[A-Za-z0-9_]*\\b/.test(document.querySelector('.ws-manager .main2').innerText.replace(/[\\w.-]+@[\\w.-]+/g,''))`), false, `No raw translation keys: ${route} ${lang}`)
      if (route === '/staff' && width === 1440) {
        // "Handle now" sits on the warning's row (owner 2026-12-03), and a status of the donut lifts and shows its count.
        if (await evaluate(`!!document.querySelector('.mgr-banner-go')`)) {
          assert.ok(await evaluate(`(()=>{const b=document.querySelector('.mgr-banner-go').getBoundingClientRect(),x=document.querySelector('.mgr-banner-text').getBoundingClientRect();return b.left>=x.right-1&&b.top<x.bottom&&b.bottom>x.top})()`),'Handle now is beside the warning')
        }
        await wait(`document.querySelectorAll('.ws-donut-legend button').length>0`, 'Status donut legend')
        await evaluate(`document.querySelector('.ws-donut-legend button').click()`)
        await wait(`document.querySelector('.ws-donut-legend button').getAttribute('aria-pressed')==='true'`, 'Status picked')
        await evaluate(`document.querySelector('.ws-donut-legend button').dispatchEvent(new MouseEvent('mouseleave'))`)
        assert.equal(await evaluate(`document.querySelector('.ws-donut-mid b').textContent`), await evaluate(`document.querySelector('.ws-donut-legend button b').textContent`), 'The middle shows the picked status count')
        assert.equal(await evaluate(`document.querySelectorAll('.ws-donut-svg circle.on').length`), 1, 'Its slice is lifted')
        await evaluate(`document.querySelector('.ws-donut-legend button').click()`)
        await wait(`document.querySelector('.ws-donut-legend button').getAttribute('aria-pressed')==='false'`, 'Second click lets go')
      }
      if (route === '/staff/review') {
        // Stages are a 2 x 2 board above one stage's list (owner 2026-12-03), not groups that open under each other.
        await wait(`document.querySelectorAll('.ol-board .ol-st').length===4`, 'Manager stage board')
        assert.equal(await evaluate(`document.querySelectorAll('.ol-sec-head[aria-expanded]').length`),0,'No stacked groups to open')
        assert.equal(await evaluate(`document.querySelectorAll('.ol-st.on').length`),1,'One stage is shown')
        assert.ok(await evaluate(`(()=>{const on=document.querySelector('.ol-st.on');return !on.classList.contains('zero')||[...document.querySelectorAll('.ol-st')].every((x)=>x.classList.contains('zero'))})()`),'The first stage with orders opens')
        const firstStage = await evaluate(`[...document.querySelectorAll('.ol-st')].indexOf(document.querySelector('.ol-st.on'))`)
        const shownRows = await evaluate(`document.querySelectorAll('.ol-row').length`)
        assert.equal(shownRows, Math.min(20, Number(await evaluate(`document.querySelector('.ol-st.on .ol-st-n').textContent`))),'The list is the chosen stage')
        assert.ok(await evaluate(`[...document.querySelectorAll('.ol-st')].every((x)=>{const r=x.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth})`),'Stage tiles stay inside the viewport')
        await evaluate(`document.querySelector('.ol-closed').click()`)
        await wait(`document.querySelector('.ol-closed').getAttribute('aria-pressed')==='true'&&!document.querySelector('.ol-st.on')`, 'Closed orders open')
        assert.ok(await evaluate(`document.querySelector('.ol-closed').textContent.includes('0')`),'Closed stage count shown')
        assert.equal(await evaluate(`document.querySelectorAll('.ol-row').length`),0)
        await evaluate(`document.querySelectorAll('.ol-st')[${firstStage}].click()`)
        await wait(`document.querySelectorAll('.ol-row').length===${shownRows}`, 'Back to the stage restores its orders')
      }
      if (lang !== 'en' && width !== 768) await shot(`${theme}-${lang}-${width}${route.replaceAll('/', '_')}`)
    }
    if (width === 360) {
      await go('/staff')
      await evaluate(`document.querySelector('.staff-sidebar-menu').click()`)
      await wait(`document.querySelector('.ws-manager').classList.contains('staff-sidebar-open')`, 'drawer opens')
      await evaluate(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))`)
      await wait(`!document.querySelector('.ws-manager').classList.contains('staff-sidebar-open')`, 'drawer closes on Escape')
    }
  }

  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })
  await evaluate(`localStorage.setItem('aivhrs-lang','en');localStorage.setItem('aivhrs-theme','light')`)

  // Dashboard numbers come from /manager/dashboard.
  await go('/staff', '.staff-kpis')
  await wait(`document.querySelector('.staff-kpis').innerText.includes('48')`, 'open orders total from the dashboard API')
  assert.ok(await evaluate(`document.body.innerText.includes('VHRS-T2')`), 'Late order listed')
  assert.ok(await evaluate(`document.body.innerText.includes('Giấy dó A4')`), 'Low stock listed')

  // Reports: group switch reloads, a reversed period shows the translated 422, Excel/PDF export through the Bearer fetch.
  await go('/staff/reports', '.mgr-table')
  calls.length = 0
  await evaluate(`[...document.querySelectorAll('.staff-period button')].find(b=>b.textContent==='Week').click()`)
  await sleep(400)
  assert.ok(calls.some((c) => c.startsWith('GET /manager/reports?') && c.includes('group=week')), 'Group change reloads the report')
  await setInput('input[type=date]', '2026-12-31')
  await wait(`document.body.innerText.includes('The start date must be on or before the end date.')`, 'INVALID_PERIOD translated')
  await evaluate(`document.querySelector('.ph .vh-link').click()`)
  await wait(`!document.body.innerText.includes('The start date must be on or before the end date.')`, 'reset period')
  calls.length = 0
  await evaluate(`[...document.querySelectorAll('.staff-page-actions button')].at(-1).click()`)
  await sleep(500)
  assert.ok(calls.some((c) => c.startsWith('GET /manager/reports/export?') && c.includes('format=xlsx')), 'Excel export')
  calls.length = 0
  await evaluate(`[...document.querySelectorAll('.staff-page-actions button')][0].click()`)
  await sleep(500)
  assert.ok(calls.some((c) => c.includes('/manager/reports/export?') && c.includes('format=pdf')), 'PDF export')

  // Robots: red banner, ack, red close with a note after confirming, job detail with process check, events and quality, incident close, catalogue.
  await go('/staff/robots', '.mgr-alert')
  assert.ok(await evaluate(`!!document.querySelector('.mgr-alert.red')`), 'Red alert stands out')
  calls.length = 0
  await evaluate(`[...document.querySelectorAll('.mgr-alert button')].find(b=>b.textContent.includes('Seen')).click()`)
  await sleep(400)
  assert.ok(calls.includes('POST /manager/alerts/12/ack'), 'Acknowledge calls the Manager route')
  const resolveBtn = `[...document.querySelectorAll('.mgr-alert.red button')].find(b=>b.textContent.includes('Close'))`
  assert.equal(await evaluate(`${resolveBtn}.disabled`), true, 'Close needs a note')
  await setInput('.mgr-alert.red input', 'Robot checked, stopped and safe')
  await evaluate(`window.confirm=()=>true`)
  calls.length = 0
  await evaluate(`${resolveBtn}.click()`)
  await sleep(400)
  assert.ok(calls.includes('POST /manager/alerts/12/resolve'), 'Manager closes a red alert')
  await evaluate(`[...document.querySelectorAll('button')].find(b=>b.textContent==='Process check').click()`)
  await wait(`document.body.innerText.includes('Process not followed') && document.body.innerText.includes('Package downloaded') && document.body.innerText.includes('Needs review') && document.body.innerText.includes('Kỹ thuật viên A')`, 'Job detail, compliance, events and quality')
  calls.length = 0
  await evaluate(`(()=>{const a=[...document.querySelectorAll('.mgr-alert')].find(x=>x.innerText.includes('Cánh tay dừng'));const i=a.querySelector('input');const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;set.call(i,'Đã thay dây');i.dispatchEvent(new Event('input',{bubbles:true}));setTimeout(()=>[...a.querySelectorAll('button')].at(-1).click(),50)})()`)
  await sleep(500)
  assert.ok(calls.includes('POST /manager/incidents/3/resolve'), 'Incident closed')
  await evaluate(`document.querySelector('details.mgr-more').open=true`)
  calls.length = 0
  await evaluate(`[...document.querySelectorAll('details.mgr-more tbody tr')][1].querySelectorAll('input[type=checkbox]')[3].click()`)
  await sleep(400)
  assert.ok(calls.includes('PATCH /manager/alert-catalog/CALIBRATION_OLD'), 'Catalogue entry changed')
  assert.equal(await evaluate(`[...document.querySelectorAll('details.mgr-more tbody tr')][0].querySelectorAll('input[type=checkbox]')[3].disabled`), true, 'Red entry e-mail is locked')

  // Opening a job from the dashboard (?job=) shows its detail directly.
  await go('/staff/robots?job=291', '.mgr-robot')
  await wait(`document.body.innerText.includes('Job #291')`, 'job opened from the URL')

  // A writing job whose run the workstation left open: the Manager closes the stuck run and records "written" in the technician's
  // place. Each needs a reason of at least 10 characters and a confirmation.
  await go('/staff/robots?job=292', '.mgr-robot')
  await wait(`document.body.innerText.includes('1 of 2') && document.body.innerText.includes('Run still open on the server')`, 'copies and the stuck run are shown')
  const jobBtn = (label) => `[...document.querySelectorAll('.mgr-actions button')].find(b=>b.textContent.includes(${JSON.stringify(label)}))`
  const reasonFor = (btn, text) => evaluate(`(()=>{const i=${btn}.closest('.mgr-actions').querySelector('input');const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;set.call(i,${JSON.stringify(text)});i.dispatchEvent(new Event('input',{bubbles:true}))})()`)
  for (const [label, short, call] of [['Close the stuck run', 'too short', 'POST /manager/runs/r39/close-orphan'], ['Record as written', 'no', 'POST /manager/jobs/292/finish-override']]) {
    assert.equal(await evaluate(`${jobBtn(label)}.disabled`), true, `${label} needs a reason`)
    await reasonFor(jobBtn(label), short)
    assert.equal(await evaluate(`${jobBtn(label)}.disabled`), true, `${label} needs at least 10 characters`)
    await reasonFor(jobBtn(label), 'Robot stopped, network dropped at the end')
    await evaluate(`window.confirm=()=>false`)
    calls.length = 0
    await evaluate(`${jobBtn(label)}.click()`)
    await sleep(300)
    assert.ok(!calls.includes(call), `${label} does nothing when the confirmation is declined`)
    await evaluate(`window.confirm=()=>true`)
    await evaluate(`${jobBtn(label)}.click()`)
    await sleep(500)
    assert.ok(calls.includes(call), `${label} calls the Manager route`)
    assert.ok(calls.includes('GET /manager/jobs/292'), `${label} reloads the job`)
  }
  await evaluate(`${jobBtn('Close the stuck run')}.closest('.panel, section, article, div').scrollIntoView({block:'center'})`)
  await shot('robots-job-override')
  // A job that is not writing and has no open run shows neither action.
  await go('/staff/robots?job=291', '.mgr-robot')
  await wait(`document.body.innerText.includes('Job #291') && document.body.innerText.includes('0 of 1')`, 'job 291 detail')
  assert.equal(await evaluate(`!!${jobBtn('Record as written')} || !!${jobBtn('Close the stuck run')}`), false, 'A paused job without an open run offers neither "written" nor closing a run')

  // A started job its technician cannot carry on: the Manager ends it as failed (audit TP-06). Reason of 10 characters, a
  // confirmation, and once it has failed the action is gone.
  const failBtn = jobBtn('End job as failed')
  await wait(`!!${failBtn}`, 'ending a started job is offered')
  assert.equal(await evaluate(`${failBtn}.disabled`), true, 'Ending a job needs a reason')
  await reasonFor(failBtn, 'too short')
  assert.equal(await evaluate(`${failBtn}.disabled`), true, 'Ending a job needs at least 10 characters')
  await reasonFor(failBtn, 'Technician is away, job goes to someone else')
  await evaluate(`window.confirm=()=>false`)
  calls.length = 0
  await evaluate(`${failBtn}.click()`)
  await sleep(300)
  assert.ok(!calls.includes('POST /manager/jobs/291/fail'), 'Ending a job does nothing when the confirmation is declined')
  await evaluate(`${failBtn}.closest('.mgr-actions').scrollIntoView({block:'center'})`)
  await shot('robots-job-fail')
  await evaluate(`window.confirm=()=>true`)
  await evaluate(`${failBtn}.click()`)
  await wait(`document.body.innerText.includes('The job has ended. The order is back in the planning queue.')`, 'job ended')
  assert.ok(calls.includes('POST /manager/jobs/291/fail'), 'Ending a job calls the Manager route')
  await wait(`!${failBtn}`, 'a failed job cannot be ended again')
  assert.equal(await evaluate(`!!${jobBtn('End job as failed')}`), false, 'No such action on a job that already failed')

  // A failed job that still holds paper: the Manager settles it once, with the spoiled sheets (stock audit K1).
  await go('/staff/robots?job=293', '.mgr-robot')
  await wait(`document.body.innerText.includes('Paper still with this job') && document.body.innerText.includes('Settle the paper of this job')`, 'held paper shown')
  const settleBox = `${jobBtn('Settle paper')}.closest('.mgr-actions')`
  await evaluate(`(()=>{const i=${settleBox}.querySelector('input');const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;set.call(i,'9');i.dispatchEvent(new Event('input',{bubbles:true}))})()`)
  assert.equal(await evaluate(`${jobBtn('Settle paper')}.disabled`), true, 'More spoiled sheets than the job holds is refused')
  await evaluate(`(()=>{const i=${settleBox}.querySelector('input');const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;set.call(i,'1');i.dispatchEvent(new Event('input',{bubbles:true}))})()`)
  await evaluate(`window.confirm=()=>true`)
  calls.length = 0
  await evaluate(`${jobBtn('Settle paper')}.click()`)
  await wait(`document.body.innerText.includes('Paper settled. 3 sheet(s) went back to the stock.')`, 'paper settled')
  assert.ok(calls.includes('POST /manager/jobs/293/stock/settle'), 'Settle calls the Manager route')
  await wait(`!${jobBtn('Settle paper')}`, 'no second settlement offered')

  // Saved paper positions of the robot (0036): the Manager sees what was measured and may take one out of use with a reason.
  await go('/staff/robots', '.mgr-robot')
  await wait(`document.body.innerText.includes('Saved paper positions · FR3-01') && document.body.innerText.includes('A5 · 148 × 210 mm')`, 'saved positions listed')
  assert.ok(await evaluate(`document.body.innerText.includes('Sizes not measured on this robot: A4, A6.')`), 'sizes never measured are named')
  assert.ok(await evaluate(`document.body.innerText.includes('Missing')`), 'a position without motion settings is flagged')
  await evaluate(`[...document.querySelectorAll('.mgr-table button.vh-link')].find(b=>b.textContent.includes('Stop using')).click()`)
  const retireBtn = jobBtn('Stop using this position')
  await wait(`!!${retireBtn}`, 'the reason field opens')
  assert.equal(await evaluate(`${retireBtn}.disabled`), true, 'Retiring needs a reason')
  await reasonFor(retireBtn, 'no')
  assert.equal(await evaluate(`${retireBtn}.disabled`), true, 'Retiring needs at least 5 characters')
  await reasonFor(retireBtn, 'The fixture was moved')
  await evaluate(`${retireBtn}.closest('.mgr-actions').scrollIntoView({block:'center'})`)
  await shot('robots-paper-positions')
  await evaluate(`window.confirm=()=>false`)
  calls.length = 0
  await evaluate(`${retireBtn}.click()`)
  await sleep(300)
  assert.ok(!calls.includes('POST /manager/paper-positions/9/retire'), 'Retiring does nothing when the confirmation is declined')
  await evaluate(`window.confirm=()=>true`)
  await evaluate(`${retireBtn}.click()`)
  await wait(`document.body.innerText.includes('This position is no longer used.') && document.body.innerText.includes('No paper position is saved for this robot yet.')`, 'position retired')
  assert.ok(calls.includes('POST /manager/paper-positions/9/retire'), 'Retiring calls the Manager route')

  // The bell: an overdue balance opens the ORDER (where the Manager closes it); only a refund to pay out opens the refunds desk.
  // Before, every workshop PAYMENT notification opened the refunds desk, which was empty for an overdue balance.
  const note = (id, msg_code, title) => ({ id, order_id: 101, type: 'PAYMENT', msg_code, title, body: title, is_read: false, read_at: null, created_at: now })
  bell = [note(1, 'PAY_LATE', 'Đơn VHRS-T1 chờ thanh toán cuối quá lâu'), note(2, 'REFUND_DUE', 'Cần hoàn tiền đơn VHRS-T1'), note(3, null, 'Thông báo thanh toán cũ')]
  await go('/staff/robots', '.mgr-robot')
  const went = []
  for (const [title, expected] of [['waited too long for the final payment', '/staff/review/101'], ['Refund needed', '/staff/refunds'], ['Thông báo thanh toán cũ', '/staff/review/101']]) {
    await evaluate(`window.__went=null;history.pushState=(s,t,url)=>{window.__went=String(url)}`)      // record the destination, stay on this page
    if (!(await evaluate(`!!document.querySelector('.nbell-pop')`))) await evaluate(`document.querySelector('.nbell-btn').click()`)
    await wait(`[...document.querySelectorAll('.nbell-pop li button')].some(b=>b.textContent.includes(${JSON.stringify(title)}))`, `bell lists: ${title}`)
    await evaluate(`[...document.querySelectorAll('.nbell-pop li button')].find(b=>b.textContent.includes(${JSON.stringify(title)})).click()`)
    await sleep(200)
    went.push(await evaluate(`window.__went`))
    assert.equal(went.at(-1), expected, `"${title}" opens ${expected}`)
  }
  bell = []

  // Reviews: hide needs a reason of five characters; filters reload.
  await go('/staff/reviews', '.mgr-alert')
  const hideBtn = `[...document.querySelectorAll('.mgr-alert')][0].querySelector('button')`
  assert.equal(await evaluate(`${hideBtn}.disabled`), true, 'Hide needs a reason')
  await setInput('.mgr-alert input', 'Spam link')
  calls.length = 0
  await evaluate(`${hideBtn}.click()`)
  await sleep(400)
  assert.ok(calls.includes('POST /manager/reviews/8/hide'), 'Review hidden with a reason')
  calls.length = 0
  await evaluate(`[...document.querySelectorAll('.staff-period button')].find(b=>b.textContent==='Hidden').click()`)
  await sleep(400)
  assert.ok(calls.some((c) => c.startsWith('GET /manager/reviews?') && c.includes('hidden=true')), 'Visibility filter reloads')

  // Role gate: a Staff account cannot open the Manager-only screens by URL and keeps the Staff sidebar.
  await command('Page.removeScriptToEvaluateOnNewDocument', { identifier: script })
  script = (await asRole('STAFF')).identifier
  meRole = 'STAFF'
  for (const route of ['/staff/reports', '/staff/robots', '/staff/reviews', '/staff/approvals']) {
    await command('Page.navigate', { url: `http://127.0.0.1:${port}${route}` })
    await wait(`!!document.querySelector('.vh-h1')`, `${route} blocked for Staff`)
    assert.equal(await evaluate(`!!document.querySelector('.ws-manager')`), false, `${route} hidden from Staff`)
  }
  await go('/staff', '.ws-staff .hd h1')
  assert.equal(await evaluate(`!!document.querySelector('.ws-manager')`), false, 'Staff keeps the Staff frame')
  assert.equal(await evaluate(`document.querySelectorAll('.staff-sidebar .staff-nav a').length`), 5, 'Staff keeps its five destinations')

  assert.deepEqual(errors, [])
  console.log('PASS: Manager in the Staff frame, 10 screens × light/dark × vi/ja/en × 1440/768/360 (no overflow, no raw keys, active sidebar item, back links, drawer); dashboard from /manager/dashboard; reports reload, translated 422, Excel/PDF export; robots ack, red close with note, job detail/compliance/events/quality, incident close, catalogue rules; reviews hide with reason and filters; Staff blocked from Manager screens. API fixtures only.')
} finally {
  ws?.close(); browser?.kill(); server.closeAllConnections(); server.close()
}
