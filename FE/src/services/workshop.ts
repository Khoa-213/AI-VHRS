import { ApiError, allPages, api, apiFile, newestFirst } from './api'
import {
  num, toOrder, toPayment,
  type Order, type OrderStatus, type OrderType, type Page, type Payment, type RawOrder, type RawPayment,
} from './orders'

/**
 * Workshop side: Staff and Manager (`/workshop/*`), Manager only (`/manager/*`), and the order chat shared with the customer.
 * Staff see the orders assigned to them plus the unassigned SUBMITTED pool; a Manager sees every order that is not a draft.
 */

/**
 * The working sketch the customer sent with the order, drawn in its paper, pen and ink (`BE/docs/FE_API_GUIDE.md` 7z-20):
 * the number of pages, or null when the order was sent without one. Version 1 of the workshop is made from it.
 */
export async function getCustomerSketchPages(orderId: number): Promise<number | null> {
  const raw = await api<{ pages: number } | null>(`/workshop/orders/${orderId}/customer-sketch`)
  return raw ? raw.pages : null
}

/** One page of that sketch as an object URL (the endpoint needs the Bearer header, so it cannot be an `<img src>`). */
export async function customerSketchPageUrl(orderId: number, page = 1): Promise<string> {
  const { blob } = await apiFile(`/workshop/orders/${orderId}/customer-sketch/preview?page=${page}`)
  return URL.createObjectURL(blob)
}

export type Complexity = 'SIMPLE' | 'MEDIUM' | 'COMPLEX'
export type RejectReason = 'TOO_OLD' | 'DAMAGED' | 'MISSING_CONTENT' | 'PROHIBITED_CONTENT' | 'OTHER'
export const REJECT_REASONS: RejectReason[] = ['TOO_OLD', 'DAMAGED', 'MISSING_CONTENT', 'PROHIBITED_CONTENT', 'OTHER']
export const COMPLEXITIES: Complexity[] = ['SIMPLE', 'MEDIUM', 'COMPLEX']

export type QuotationStatus = 'DRAFT' | 'PENDING_APPROVAL' | 'SENT' | 'APPROVED' | 'CHANGES_REQUESTED' | 'EXPIRED' | 'CANCELLED' | 'SUPERSEDED'
export type AdjustmentStatus = 'NONE' | 'WITHIN_THRESHOLD' | 'PENDING_MANAGER' | 'APPROVED' | 'REJECTED'
export type JobStatus = 'SCHEDULED' | 'PREPARING' | 'WRITING' | 'PAUSED' | 'WRITTEN' | 'PHOTO_UPLOADED' | 'DONE' | 'FAILED' | 'REWRITE_REQUIRED' | 'CANCELLED'

// ---------- orders ----------

export interface WorkOrder extends Order {
  customerName: string
  assignedStaffId: number | null
  complexity: Complexity | null
  privacyAcceptedAt: string | null
  finalSketchVersion: number | null
  openQuotationId: number | null
}

interface RawWork extends RawOrder {
  customer_name?: string
  assigned_staff_id?: number | null
  complexity?: Complexity | null
  privacy_accepted_at?: string | null
  final_sketch_version?: number | null
  open_quotation_id?: number | null
}

const toWork = (o: RawWork): WorkOrder => ({
  ...toOrder(o),
  customerName: o.customer_name ?? '',
  assignedStaffId: o.assigned_staff_id ?? null,
  complexity: o.complexity ?? null,
  privacyAcceptedAt: o.privacy_accepted_at ?? null,
  finalSketchVersion: o.final_sketch_version ?? null,
  openQuotationId: o.open_quotation_id ?? null,
})

export interface WorkQuery {
  status?: OrderStatus | OrderStatus[]
  q?: string
  orderType?: string
  unassigned?: boolean
  mine?: boolean
  orderIds?: number[]
  page?: number
  pageSize?: number
}

/**
 * One page of the queue, newest submission first (owner 2026-12-07). The backend only pages oldest first, so page `p` here
 * is the p-th window counted from the end: the first answer gives the total, then the server pages that hold the window
 * are read and turned round.
 */
export async function listWorkNewest(opts: WorkQuery = {}): Promise<Page<WorkOrder>> {
  const page = opts.page ?? 1, pageSize = opts.pageSize ?? 50
  const first = await listWork({ ...opts, page: 1, pageSize })
  const end = Math.max(0, first.total - (page - 1) * pageSize)
  const start = Math.max(0, end - pageSize)
  const from = Math.floor(start / pageSize) + 1
  const pages = end > start ? Array.from({ length: Math.ceil(end / pageSize) - from + 1 }, (_, i) => from + i) : []
  const loaded = await Promise.all(pages.map(async (n) => (n === 1 ? first : await listWork({ ...opts, page: n, pageSize })).items))
  const offset = (from - 1) * pageSize
  return { items: loaded.flat().slice(start - offset, end - offset).reverse(), total: first.total, page, pageSize }
}

export async function listWork(opts: WorkQuery = {}): Promise<Page<WorkOrder>> {
  if ((opts.mine || opts.q || opts.orderIds) && !(await supportsQueueApi())) {
    const { orders, actorId } = await legacyQueue()
    const needle = opts.q?.trim().toLocaleLowerCase()
    const statuses = [opts.status ?? []].flat()
    const rows = orders.filter((o) => (!opts.mine || o.assignedStaffId === actorId)
      && (!opts.unassigned || o.assignedStaffId === null && o.status === 'SUBMITTED')
      && (!statuses.length || statuses.includes(o.status))
      && (!opts.orderType || o.type === opts.orderType)
      && (!opts.orderIds || opts.orderIds.includes(o.id))
      && (!needle || o.code.toLocaleLowerCase().includes(needle) || o.customerName.toLocaleLowerCase().includes(needle)))
      .sort((a, b) => Date.parse(a.submittedAt ?? a.createdAt) - Date.parse(b.submittedAt ?? b.createdAt) || a.id - b.id)
    const page = opts.page ?? 1, pageSize = opts.pageSize ?? 50
    return { items: rows.slice((page - 1) * pageSize, page * pageSize), total: rows.length, page, pageSize }
  }
  const q = new URLSearchParams()
  for (const st of [opts.status ?? []].flat()) q.append('status', st)
  if (opts.q?.trim()) q.set('q', opts.q.trim())
  if (opts.orderType) q.set('order_type', opts.orderType)
  if (opts.unassigned) q.set('unassigned', 'true')
  if (opts.mine) q.set('mine', 'true')
  for (const id of opts.orderIds ?? []) q.append('order_ids', String(id))
  q.set('page', String(opts.page ?? 1))
  q.set('page_size', String(opts.pageSize ?? 50))
  const r = await api<{ items: RawWork[]; total: number; page: number; page_size: number }>(`/workshop/orders?${q}`)
  return { items: r.items.map(toWork), total: r.total, page: r.page, pageSize: r.page_size }
}

/** Every matching order, newest submission first (the backend pages them oldest first). */
export const allWork = async (opts: Omit<WorkQuery, 'page' | 'pageSize'> = {}): Promise<WorkOrder[]> =>
  newestFirst(await allPages((page) => listWork({ ...opts, page, pageSize: 100 }), 100), (o) => o.submittedAt ?? o.createdAt)

export const getWork = async (id: number): Promise<WorkOrder> => toWork(await api<RawWork>(`/workshop/orders/${id}`))

export interface QueueCounts { pool: number; mine: Partial<Record<OrderStatus, number>> }
let queueSupport: Promise<boolean> | undefined
function supportsQueueApi(): Promise<boolean> {
  return queueSupport ??= api<QueueCounts>('/workshop/queue-counts').then(() => true).catch((e) => {
    queueSupport = undefined
    if (e instanceof ApiError && e.status === 404) { queueSupport = Promise.resolve(false); return false }
    throw e
  })
}

// Older deployments ignore new query parameters. Read all authorized pages before filtering,
// so counts/search never silently refer only to the first page or include another Staff's pool.
let legacyPending: Promise<{ orders: WorkOrder[]; actorId: number }> | undefined
function legacyQueue() {
  if (!legacyPending) {
    legacyPending = Promise.all([
      api<{ id: number }>('/me'),
      allPages(async (page) => {
        const r = await api<{ items: RawWork[]; total: number }>(`/workshop/orders?page=${page}&page_size=100`)
        return { items: r.items.map(toWork), total: r.total }
      }, 100),
    ]).then(([actor, orders]) => ({ actorId: actor.id, orders })).finally(() => { legacyPending = undefined })
  }
  return legacyPending
}

export async function queueCounts(): Promise<QueueCounts> {
  if (queueSupport && !(await queueSupport)) return legacyCounts()
  try {
    const counts = await api<QueueCounts>('/workshop/queue-counts')
    queueSupport = Promise.resolve(true)
    return counts
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 404) throw e
    queueSupport = Promise.resolve(false)
    return legacyCounts()
  }
}

async function legacyCounts(): Promise<QueueCounts> {
  const { orders, actorId } = await legacyQueue()
  const mine: QueueCounts['mine'] = {}
  for (const o of orders) if (o.assignedStaffId === actorId) mine[o.status] = (mine[o.status] ?? 0) + 1
  return { pool: orders.filter((o) => o.assignedStaffId === null && o.status === 'SUBMITTED').length, mine }
}

export const claimOrder = async (id: number) => toWork(await api<RawWork>(`/workshop/orders/${id}/claim`, { method: 'POST' }))

/** Intake decisions are Staff only: a Manager gets 403 and assigns the order with `assignStaff` instead. */
export const acceptOrder = async (id: number) =>
  toWork(await api<RawWork>(`/workshop/orders/${id}/accept`, { method: 'POST', body: {} }))

export const rejectOrder = async (id: number, reason: RejectReason, note: string) =>
  toWork(await api<RawWork>(`/workshop/orders/${id}/reject`, {
    method: 'POST',
    body: { reason, note: note.trim() || null },
  }))

export const requestInfo = async (id: number, note: string) =>
  toWork(await api<RawWork>(`/workshop/orders/${id}/request-info`, {
    method: 'POST',
    body: { note },
  }))

// ---------- sketches ----------

export interface Sketch {
  id: number
  version: number
  similarity: number | null
  complexity: Complexity | null
  writingSec: number | null
  strokeMm: number | null
  penLifts: number | null
  note: string | null
  isFinal: boolean
  createdAt: string
  /** Temporary links (10 minutes) to the JPEG the customer sees, one per page. */
  imageUrls: string[]
  warnings: string[]
}

interface RawSketch {
  id: number; version: number; similarity_score: string | null; suggested_complexity: Complexity | null
  estimated_writing_sec: number | null; total_stroke_mm: string | null; pen_lift_count: number | null
  approach_note: string | null; is_final: boolean; created_at: string
  image_urls?: string[]; warnings?: string[]
}

const toSketch = (s: RawSketch): Sketch => ({
  id: s.id, version: s.version, similarity: num(s.similarity_score), complexity: s.suggested_complexity,
  writingSec: s.estimated_writing_sec, strokeMm: num(s.total_stroke_mm), penLifts: s.pen_lift_count,
  note: s.approach_note, isFinal: s.is_final, createdAt: s.created_at,
  imageUrls: s.image_urls ?? [], warnings: s.warnings ?? [],
})

export const listSketches = async (orderId: number) => (await api<RawSketch[]>(`/workshop/orders/${orderId}/sketches`)).map(toSketch)

export const generateSketch = async (orderId: number, body: { paper_size?: 'A6' | 'A5' | 'A4'; approach_note?: string; seed?: number }) =>
  toSketch(await api<RawSketch>(`/workshop/orders/${orderId}/sketches/generate`, { method: 'POST', body }))

export const patchSketch = async (orderId: number, version: number, body: { approach_note?: string | null; suggested_complexity?: Complexity | null }) =>
  toSketch(await api<RawSketch>(`/workshop/orders/${orderId}/sketches/${version}`, { method: 'PATCH', body }))

/** The full pen path of a version (`vhrs-trajectory/1`, millimetres), to download or check. */
export const sketchTrajectory = async (orderId: number, version: number): Promise<unknown> =>
  (await api<{ trajectory: unknown }>(`/workshop/orders/${orderId}/sketches/${version}`)).trajectory

/** A version for the editor: the pen path and, when the backend has it, the `vhrs-sketch/2` document (stroke ids). */
export const sketchForEdit = async (orderId: number, version: number) => {
  const r = await api<{ trajectory: unknown; document?: unknown }>(`/workshop/orders/${orderId}/sketches/${version}`)
  return { trajectory: r.trajectory, document: r.document ?? null }
}

/**
 * One Geometry Engine edit on the latest version (`POST .../sketches/{v}/edit`) -> a new version. Unlike an upload it
 * keeps the OT-1 restoration regions, which a faithful order needs to be finalized (`FAITHFUL_NEEDS_REGIONS`).
 */
export const editSketchStrokes = async (orderId: number, version: number, body: { op: 'delete'; stroke_ids: string[]; note: string }) =>
  toSketch(await api<RawSketch>(`/workshop/orders/${orderId}/sketches/${version}/edit`, { method: 'POST', body }))

/**
 * OT-1: the customer's photos placed on a page of `size` where the restoration engine puts them (photo n -> page n), for the
 * editor's background. Each link is a JPEG of the whole page (10 minutes); `null` when that photo cannot be used.
 */
/** `size`: 'A4' | 'A5' | 'A6' or a real sheet "WxH" in mm (migration 0040). */
export const sketchBackdrops = async (orderId: number, size: string): Promise<(string | null)[]> =>
  (await api<{ page: number; url: string | null }[]>(`/workshop/orders/${orderId}/sketch-backdrops?paper_size=${encodeURIComponent(size)}`))
    .sort((a, b) => a.page - b.page).map((b) => b.url)

/** Saves a hand-made or edited trajectory as a new version (the only way to sketch a learned-handwriting order). */
/** `baseVersion`: the version opened in the editor, so a restoration keeps which strokes come from the customer's photo. */
export const uploadTrajectory = async (orderId: number, trajectory: unknown, note?: string, baseVersion?: number) =>
  toSketch(await api<RawSketch>(`/workshop/orders/${orderId}/sketches`, {
    method: 'POST',
    body: { trajectory, ...(note?.trim() ? { approach_note: note.trim() } : {}), ...(baseVersion ? { base_version: baseVersion } : {}) },
  }))

/**
 * The version that ends up final may be a newer one: the same picture with the strokes put in another order by InkSight.
 * `409 STROKE_ORDER_PENDING` while the GPU machine is still at it (`strokeOrderWait`); `skip` finalizes without waiting.
 */
export const finalizeSketch = async (orderId: number, version: number, skip = false) =>
  toSketch(await api<RawSketch>(`/workshop/orders/${orderId}/sketches/${version}/finalize${skip ? '?skip_stroke_order=true' : ''}`, { method: 'POST' }))

/** How long to wait when finalizing was answered with `STROKE_ORDER_PENDING`; null for any other error. */
export function strokeOrderWait(e: unknown): { retrySec: number; leftSec: number } | null {
  if (!(e instanceof ApiError) || e.code !== 'STROKE_ORDER_PENDING') return null
  const d = (e.details ?? {}) as { retry_after_seconds?: number; seconds_left?: number }
  return { retrySec: Math.max(1, d.retry_after_seconds ?? 5), leftSec: d.seconds_left ?? 0 }
}

/** What InkSight (on the GPU machine) made of one version: `BE/app/api/staff_schemas.py` StrokeOrderOut. */
export interface InkSight {
  version: number
  state: 'OFF' | 'NOT_APPLICABLE' | 'PENDING' | 'RUNNING' | 'READY' | 'FAILED'
  reason: string | null
  workerAlive: boolean
  /** The step runs for this version. */
  offered: boolean
  /** InkSight's own strokes may be used (the customer allowed help). Else it only puts the sketch's strokes in another order. */
  redraws: boolean
  /** They can be taken with `adoptInk`. */
  available: boolean
  words: number | null
  wordsUsed: number | null
  /** Words whose strokes got another order or direction. */
  orderWords: number | null
  orderChanged: number | null
  /** Temporary links (10 minutes), one per page. */
  imageUrls: string[]
}

interface RawStrokeOrder {
  state: InkSight['state']; mode: 'inksight' | 'shadow' | 'off'; reason: string | null; worker_alive: boolean
  words: number | null; words_changed: number | null
  ink: { allowed: boolean; available: boolean; words: number | null; words_used: number | null; preview_urls: string[] }
}

const toInkSight = (version: number, r: RawStrokeOrder): InkSight => ({
  version, state: r.state, reason: r.reason, workerAlive: r.worker_alive,
  offered: r.mode === 'inksight' && r.state !== 'OFF' && !['ORDER_TYPE', 'ALREADY_ORDERED'].includes(r.reason ?? ''),
  redraws: r.ink.allowed, orderWords: r.words, orderChanged: r.words_changed,
  available: r.ink.available, words: r.ink.words, wordsUsed: r.ink.words_used, imageUrls: r.ink.preview_urls,
})

const strokeOrderPath = (orderId: number, version: number) => `/workshop/orders/${orderId}/sketches/${version}/stroke-order`

export const getInkSight = async (orderId: number, version: number) =>
  toInkSight(version, await api<RawStrokeOrder>(strokeOrderPath(orderId, version)))

export const retryInkSight = async (orderId: number, version: number) =>
  toInkSight(version, await api<RawStrokeOrder>(`${strokeOrderPath(orderId, version)}/retry`, { method: 'POST' }))

/** Saves InkSight's drawing as a new version, not final yet. Pressed twice, it answers with the same version. */
export const adoptInk = async (orderId: number, version: number) =>
  toSketch(await api<RawSketch>(`${strokeOrderPath(orderId, version)}/adopt`, { method: 'POST' }))

// ---------- quotations ----------

export interface WorkQuotation {
  id: number
  version: number
  sketchId: number
  status: QuotationStatus
  adjustment: AdjustmentStatus
  lines: { option: number; item: string; calc: string; amount: number }[]
  options: { option: number; paper: string; pen: string; ink: string; total: number; minDeposit: number }[]
  chosenOption: number | null
  charCount: number
  quantity: number
  complexity: Complexity
  computedTotal: number
  adjustedTotal: number | null
  adjustmentPct: number | null
  adjustmentReason: string | null
  finalTotal: number
  minDepositPct: number
  eta: string | null
  sentAt: string | null
  validUntil: string | null
  hasPdf: boolean
  /** What the customer wrote when they asked for changes to this version. */
  customerNote: string | null
  createdAt: string
}

interface RawWorkQuotation {
  id: number; version: number; sketch_id: number; status: QuotationStatus; adjustment_status: AdjustmentStatus
  line_items: { option?: number; item?: string; calc?: string; amount?: number | string }[]
  options?: { option: number; paper: string; pen: string; ink: string; total: number; min_deposit: number }[]
  chosen_option: number | null; char_count: number; quantity: number; complexity: Complexity
  computed_total: string; adjusted_total: string | null; adjustment_pct: string | null; adjustment_reason: string | null
  final_total: string; min_deposit_pct: string; eta: string | null; sent_at: string | null; valid_until: string | null
  has_pdf?: boolean; customer_note: string | null; created_at: string
}

const toQuotation = (q: RawWorkQuotation): WorkQuotation => ({
  id: q.id, version: q.version, sketchId: q.sketch_id, status: q.status, adjustment: q.adjustment_status,
  lines: q.line_items.map((l) => ({ option: l.option ?? 1, item: l.item ?? '', calc: l.calc ?? '', amount: Number(l.amount ?? 0) })),
  options: (q.options ?? []).map((o) => ({ option: o.option, paper: o.paper, pen: o.pen, ink: o.ink, total: o.total, minDeposit: o.min_deposit })),
  chosenOption: q.chosen_option, charCount: q.char_count, quantity: q.quantity, complexity: q.complexity,
  computedTotal: num(q.computed_total) ?? 0, adjustedTotal: num(q.adjusted_total), adjustmentPct: num(q.adjustment_pct),
  adjustmentReason: q.adjustment_reason, finalTotal: num(q.final_total) ?? 0, minDepositPct: num(q.min_deposit_pct) ?? 50,
  eta: q.eta, sentAt: q.sent_at, validUntil: q.valid_until, hasPdf: !!q.has_pdf, customerNote: q.customer_note, createdAt: q.created_at,
})

export const listQuotations = async (orderId: number) =>
  (await api<RawWorkQuotation[]>(`/workshop/orders/${orderId}/quotations`)).map(toQuotation)

export interface MaterialOption {
  paper_type_id: number
  pen_type_id: number
  ink_color_id: number
}

/** One paper, pen and ink combination Staff may still offer; names come from the catalog. */
export interface MaterialCombo extends MaterialOption { paper: string; pen: string; ink: string }

export interface MaterialSuggestions {
  /** The customer asked the workshop to suggest materials. */
  enabled: boolean
  /** The customer's own picks (0 when left to the workshop) and their names. */
  fixed: MaterialOption & { paper: string | null; pen: string | null; ink: string | null }
  /** All combinations; `combos` holds at most the first 60. */
  total: number
  combos: MaterialCombo[]
}

interface RawMaterialSuggestions {
  suggest_enabled: boolean
  fixed: { paper_type_id: number | null; pen_type_id: number | null; ink_color_id: number | null; paper_type_id_name?: string | null; pen_type_id_name?: string | null; ink_color_id_name?: string | null }
  total: number
  combos: MaterialCombo[]
}

/** `GET /workshop/orders/{id}/material-suggestions`: combinations that keep the customer's choices and the compatibility rules. */
export async function materialSuggestions(orderId: number): Promise<MaterialSuggestions> {
  const r = await api<RawMaterialSuggestions>(`/workshop/orders/${orderId}/material-suggestions`)
  return {
    enabled: r.suggest_enabled,
    fixed: {
      paper_type_id: r.fixed.paper_type_id ?? 0, pen_type_id: r.fixed.pen_type_id ?? 0, ink_color_id: r.fixed.ink_color_id ?? 0,
      paper: r.fixed.paper_type_id_name ?? null, pen: r.fixed.pen_type_id_name ?? null, ink: r.fixed.ink_color_id_name ?? null,
    },
    total: r.total,
    combos: r.combos ?? [],
  }
}

export const createQuotation = async (orderId: number, body: { complexity?: Complexity; char_count?: number; options?: MaterialOption[]; eta?: string }) =>
  toQuotation(await api<RawWorkQuotation>(`/workshop/orders/${orderId}/quotations`, { method: 'POST', body }))

export const adjustQuotation = async (id: number, adjustedTotal: number, reason: string) =>
  toQuotation(await api<RawWorkQuotation>(`/workshop/quotations/${id}/adjustment`, { method: 'PUT', body: { adjusted_total: adjustedTotal, reason } }))

export const clearAdjustment = async (id: number) =>
  toQuotation(await api<RawWorkQuotation>(`/workshop/quotations/${id}/adjustment`, { method: 'DELETE' }))

export const sendQuotation = async (id: number) =>
  toQuotation(await api<RawWorkQuotation>(`/workshop/quotations/${id}/send`, { method: 'POST' }))

export const cancelQuotation = async (id: number) =>
  toQuotation(await api<RawWorkQuotation>(`/workshop/quotations/${id}/cancel`, { method: 'POST' }))

export const quotationPdf = async (id: number) => (await api<{ url: string }>(`/workshop/quotations/${id}/pdf`)).url

// ---------- read-only extras of an order ----------

export const orderPayments = async (orderId: number): Promise<Payment[]> =>
  (await api<RawPayment[]>(`/workshop/orders/${orderId}/payments`)).map(toPayment)

export interface Job {
  id: number
  orderId: number
  orderCode: string
  /** Null while the technician has not picked one of their robots (migration 0032). */
  robotId: number | null
  robotCode: string
  technicianId: number
  technicianName: string
  status: JobStatus
  isRewrite: boolean
  slotStart: string
  slotEnd: string
  durationMin: number
  /** Against its slot (2026-12-23). MISSED: only a reschedule helps. OVERRUN: still running after `slotEnd`, until about `expectedEnd`. */
  slotState: SlotState
  expectedEnd: string
  /** Why the technician started off schedule; null when as planned. */
  startReason: string | null
  /** When the robot really began to write, and when it was done. */
  startedAt: string | null
  finishedAt: string | null
  /** Of the order; only the Manager's schedule endpoints send them (undefined = not known). */
  penCategory?: string | null
  eta: string | null
}

export type SlotState = 'WAITING' | 'OPEN' | 'LATE' | 'MISSED' | 'RUNNING' | 'OVERRUN' | 'CLOSED'

interface RawJob {
  id: number; order_id: number; order_code?: string; robot_id: number | null; robot_code?: string; technician_id: number
  technician_name?: string; status: JobStatus; is_rewrite: boolean; slot_start: string; slot_end: string
  estimated_duration_min: number; slot_state?: SlotState; expected_end?: string | null; start_exception?: { reason: string } | null
  started_at?: string | null; finished_at?: string | null; pen_category?: string | null; order_eta?: string | null
}

const toJob = (j: RawJob): Job => ({
  id: j.id, orderId: j.order_id, orderCode: j.order_code ?? '', robotId: j.robot_id, robotCode: j.robot_code ?? '',
  technicianId: j.technician_id, technicianName: j.technician_name ?? '', status: j.status, isRewrite: j.is_rewrite,
  slotStart: j.slot_start, slotEnd: j.slot_end, durationMin: j.estimated_duration_min,
  slotState: j.slot_state ?? 'CLOSED', expectedEnd: j.expected_end ?? j.slot_end, startReason: j.start_exception?.reason ?? null,
  startedAt: j.started_at ?? null, finishedAt: j.finished_at ?? null, penCategory: j.pen_category, eta: j.order_eta ?? null,
})

export const orderJobs = async (orderId: number) => (await api<RawJob[]>(`/workshop/orders/${orderId}/jobs`)).map(toJob)

/** A finished-product photo of one of the order's jobs, with the technician's QC verdict. `url` is signed and expires. */
export interface WorkshopPhoto {
  id: number
  jobId: number
  jobStatus: JobStatus
  kind: 'OVERALL' | 'CLOSE_UP' | 'OTHER'
  qcResult: 'PASS' | 'FAIL' | null
  qcNote: string | null
  createdAt: string
  url: string | null
}

interface RawWorkshopPhoto {
  id: number; job_id: number; job_status: JobStatus; kind: WorkshopPhoto['kind']; qc_result: WorkshopPhoto['qcResult']
  qc_note: string | null; created_at: string; url?: string | null
}

/** `GET /workshop/orders/{id}/product-photos`: every live photo of the order's jobs, newest job first (read only). */
export const orderProductPhotos = async (orderId: number): Promise<WorkshopPhoto[]> =>
  (await api<RawWorkshopPhoto[]>(`/workshop/orders/${orderId}/product-photos`)).map((p) => ({
    id: p.id, jobId: p.job_id, jobStatus: p.job_status, kind: p.kind, qcResult: p.qc_result, qcNote: p.qc_note,
    createdAt: p.created_at, url: p.url ?? null,
  }))

// ---------- manager ----------

export interface StaffBrief {
  id: number
  fullName: string
  email: string
  openOrders: number
}

export const getStaffDirectory = async (): Promise<StaffBrief[]> =>
  (await api<{ id: number; full_name: string; email: string; open_orders: number }[]>('/manager/staff')).map((s) => ({
    id: s.id, fullName: s.full_name, email: s.email, openOrders: s.open_orders,
  }))

export const assignStaff = async (orderId: number, staffId: number) =>
  toWork(await api<RawWork>(`/manager/orders/${orderId}/assignment`, { method: 'PUT', body: { staff_id: staffId } }))

export async function pendingApprovals(page = 1, pageSize = 50): Promise<Page<WorkQuotation & { orderId: number }>> {
  const r = await api<{ items: (RawWorkQuotation & { order_id: number })[]; total: number; page: number; page_size: number }>(
    `/manager/quotations/pending-approval?page=${page}&page_size=${pageSize}`,
  )
  return { items: r.items.map((q) => ({ ...toQuotation(q), orderId: q.order_id })), total: r.total, page: r.page, pageSize: r.page_size }
}

/** Every adjustment waiting for the Manager, newest first. */
export const allPendingApprovals = async () =>
  newestFirst(await allPages((page) => pendingApprovals(page, 100), 100), (q) => q.createdAt)

export const approveAdjustment = async (id: number) =>
  toQuotation(await api<RawWorkQuotation>(`/manager/quotations/${id}/approve-adjustment`, { method: 'POST' }))

export const rejectAdjustment = async (id: number, reason: string) =>
  toQuotation(await api<RawWorkQuotation>(`/manager/quotations/${id}/reject-adjustment`, { method: 'POST', body: { reason } }))

export interface QueueRow {
  orderId: number
  code: string
  customerName: string
  type: string
  quantity: number
  /** Copies the next job writes: fewer than `quantity` when only the ones that failed QC are written again. */
  copies: number
  eta: string | null
  production: string
  confirmedAt: string | null
  durationMin: number | null
}

export async function scheduleQueue(page = 1): Promise<Page<QueueRow>> {
  const r = await api<{
    items: {
      order_id: number; code: string; customer_name: string; order_type: string; quantity: number; copies?: number; eta: string | null
      production_status: string; confirmed_at: string | null; duration_min: number | null
    }[]
    total: number; page: number; page_size: number
  }>(`/manager/schedule/queue?page=${page}&page_size=50`)
  return {
    items: r.items.map((x) => ({
      orderId: x.order_id, code: x.code, customerName: x.customer_name, type: x.order_type, quantity: x.quantity, copies: x.copies ?? x.quantity, eta: x.eta,
      production: x.production_status, confirmedAt: x.confirmed_at, durationMin: x.duration_min,
    })),
    total: r.total, page: r.page, pageSize: r.page_size,
  }
}

export interface Suggestion {
  robotId: number
  robotCode: string
  isSimulated: boolean
  technicianId: number
  technicianName: string
  slotStart: string
  slotEnd: string
  finishBy: string
  etaRisk: boolean
}

export interface SuggestionSet {
  durationMin: number
  writingSecPerCopy: number
  quantity: number
  eta: string | null
  penCategory?: string | null
  stockWarnings: string[]
  suggestions: Suggestion[]
}

export interface ScheduleConfig {
  workingHours: { days: number[]; start: string; end: string; utcOffsetMin: number }
  etaBufferDays: number
  leadMin: number
  slotStepMin: number
}

export async function scheduleConfig(): Promise<ScheduleConfig> {
  const r = await api<{
    working_hours: { days: number[]; start: string; end: string; utc_offset_min: number }
    eta_buffer_days: number; lead_min: number; slot_step_min: number
  }>('/manager/schedule/config')
  return {
    workingHours: { days: r.working_hours.days, start: r.working_hours.start, end: r.working_hours.end, utcOffsetMin: r.working_hours.utc_offset_min },
    etaBufferDays: r.eta_buffer_days, leadMin: r.lead_min, slotStepMin: r.slot_step_min,
  }
}

export async function scheduleSuggestion(orderId: number): Promise<SuggestionSet> {
  const r = await api<{
    duration_min: number; writing_sec_per_copy: number; quantity: number; eta: string | null; pen_category?: string | null; stock_warnings: string[]
    suggestions: {
      robot_id: number; robot_code: string; is_simulated: boolean; technician_id: number; technician_name: string
      slot_start: string; slot_end: string; finish_by: string; eta_risk: boolean
    }[]
  }>(`/manager/orders/${orderId}/schedule-suggestion`)
  return {
    durationMin: r.duration_min, writingSecPerCopy: r.writing_sec_per_copy, quantity: r.quantity, eta: r.eta, penCategory: r.pen_category,
    stockWarnings: r.stock_warnings,
    suggestions: r.suggestions.map((s) => ({
      robotId: s.robot_id, robotCode: s.robot_code, isSimulated: s.is_simulated, technicianId: s.technician_id,
      technicianName: s.technician_name, slotStart: s.slot_start, slotEnd: s.slot_end, finishBy: s.finish_by, etaRisk: s.eta_risk,
    })),
  }
}

/** `robot_id` is optional: without it the technician picks one of their robots before preparing. */
export const scheduleOrder = async (orderId: number, body: { robot_id?: number; technician_id: number; slot_start: string; note?: string }) =>
  toJob(await api<RawJob>(`/manager/orders/${orderId}/schedule`, { method: 'POST', body }))

export const unscheduleJob = async (jobId: number, reason: string) =>
  toJob(await api<RawJob>(`/manager/jobs/${jobId}/unschedule`, { method: 'POST', body: { reason } }))

export const rescheduleJob = async (jobId: number, body: { robot_id?: number; technician_id?: number; slot_start?: string; reason: string }) =>
  toJob(await api<RawJob>(`/manager/jobs/${jobId}/reschedule`, { method: 'POST', body }))

/** Jobs that hold a robot and a technician, overlapping [from, to) (the backend's `ACTIVE_JOB_STATUSES`). */
export const calendarJobs = (from: string, to: string): Promise<Job[]> =>
  allPages(async (page) => {
    const q = new URLSearchParams({ from, to, page: String(page), page_size: '200' })
    for (const st of ['SCHEDULED', 'PREPARING', 'WRITING', 'PAUSED']) q.append('status', st)
    const r = await api<{ items: RawJob[]; total: number }>(`/manager/jobs?${q}`)
    return { items: r.items.map(toJob), total: r.total }
  }, 200)

export async function listJobs(opts: { status?: JobStatus[]; page?: number } = {}): Promise<Page<Job>> {
  const q = new URLSearchParams()
  for (const st of opts.status ?? []) q.append('status', st)
  q.set('page', String(opts.page ?? 1))
  q.set('page_size', '50')
  const r = await api<{ items: RawJob[]; total: number; page: number; page_size: number }>(`/manager/jobs?${q}`)
  return { items: r.items.map(toJob), total: r.total, page: r.page, pageSize: r.page_size }
}

// ---------- chat (customer and workshop share these) ----------

export type MessageKind = 'TEXT' | 'ORDER_CARD'

/** The order a customer shared with `kind = ORDER_CARD`, as it is now (not a copy from when it was sent). */
export interface OrderCard {
  code: string
  type: OrderType
  status: OrderStatus
  quantity: number
  total: number | null
}

export interface Message {
  id: number
  mine: boolean
  kind: MessageKind
  card: OrderCard | null
  body: string | null
  attachments: { url: string; mime: string }[]
  readAt: string | null
  createdAt: string
}

export interface MessagePage {
  items: Message[]
  total: number
  unread: number
}

interface RawMessage {
  id: number; mine: boolean; kind?: MessageKind; body: string | null; attachments: { url: string; mime: string }[]
  order_card?: { code: string; order_type: OrderType; order_status: OrderStatus; quantity: number; total_amount: string | null } | null
  read_at: string | null; created_at: string
}

const toMessage = (m: RawMessage): Message => ({
  id: m.id, mine: m.mine, kind: m.kind ?? 'TEXT', body: m.body, attachments: m.attachments, readAt: m.read_at, createdAt: m.created_at,
  card: m.order_card
    ? { code: m.order_card.code, type: m.order_card.order_type, status: m.order_card.order_status, quantity: m.order_card.quantity, total: num(m.order_card.total_amount) }
    : null,
})

export const CHAT_IMAGES = ['image/jpeg', 'image/png']
export const CHAT_MAX_MB = 5

export async function listMessages(orderId: number): Promise<MessagePage> {
  // latest=true: the newest 100. Page 1 of the plain listing is the OLDEST 100, so message 101 never showed (audit SD-03).
  const r = await api<{ items: RawMessage[]; total: number; unread: number }>(`/orders/${orderId}/messages?latest=true&page_size=100`)
  // The API answers newest first or oldest first depending on the page; a chat reads oldest to newest.
  return { items: r.items.map(toMessage).sort((a, b) => a.createdAt.localeCompare(b.createdAt) || a.id - b.id), total: r.total, unread: r.unread }
}

export async function sendMessage(orderId: number, body: string, image?: File): Promise<Message> {
  let attachments: { path: string }[] | undefined
  if (image) {
    const t = await api<{ path: string; upload_url: string; method: string }>(`/orders/${orderId}/messages/upload-url`, {
      method: 'POST',
      body: { mime_type: image.type, size_bytes: image.size },
    })
    const res = await fetch(t.upload_url, { method: t.method || 'PUT', headers: { 'Content-Type': image.type }, body: image })
    if (!res.ok) throw new ApiError(res.status, 'UPLOAD_FAILED', 'Upload failed')
    attachments = [{ path: t.path }]
  }
  return toMessage(await api<RawMessage>(`/orders/${orderId}/messages`, {
    method: 'POST',
    body: { body: body.trim() || null, ...(attachments ? { attachments } : {}) },
  }))
}

/** Customer only: shares this order's card in its chat. Sending again within 10 minutes returns the same card. */
export const sendOrderCard = async (orderId: number): Promise<Message> =>
  toMessage(await api<RawMessage>(`/orders/${orderId}/messages`, { method: 'POST', body: { kind: 'ORDER_CARD' } }))

export const markMessagesRead = (orderId: number) => api(`/orders/${orderId}/messages/read`, { method: 'POST' })

export interface Robot {
  id: number
  code: string
  station: string | null
  status: 'AVAILABLE' | 'BUSY' | 'MAINTENANCE' | 'BROKEN'
  isSimulated: boolean
  penCategories: string[]
  /** The technician this robot is given to (migration 0032); null = nobody. */
  technicianId: number | null
  technicianName: string | null
}

interface RawRobot {
  id: number; code: string; station: string | null; status: Robot['status']; is_simulated: boolean; supported_pen_categories: string[] | null
  technician_id?: number | null; technician_name?: string | null
}
const toRobot = (r: RawRobot): Robot => ({
  id: r.id, code: r.code, station: r.station, status: r.status, isSimulated: r.is_simulated, penCategories: r.supported_pen_categories ?? [],
  technicianId: r.technician_id ?? null, technicianName: r.technician_name ?? null,
})

export const listRobots = async (): Promise<Robot[]> => (await api<RawRobot[]>('/manager/robots')).map(toRobot)

/** Give a robot to a technician for good (one technician per robot); giving it again moves it. `409 ROBOT_HAS_ACTIVE_JOBS` lists the jobs to move first. */
export const assignRobot = async (robotId: number, technicianId: number) =>
  toRobot(await api<RawRobot>(`/manager/robots/${robotId}/technician`, { method: 'PUT', body: { technician_id: technicianId } }))
export const unassignRobot = async (robotId: number) =>
  toRobot(await api<RawRobot>(`/manager/robots/${robotId}/technician`, { method: 'DELETE' }))

export interface TechnicianRobot {
  id: number
  code: string
  status: Robot['status']
  /** Pen categories it takes; none = any pen. */
  pens: string[] | null
}

export interface Technician {
  id: number
  fullName: string
  email: string
  activeJobs: number
  /** Robots given to this technician (migration 0032). */
  robots: TechnicianRobot[]
}

export const listTechnicians = async (): Promise<Technician[]> =>
  (await api<{ id: number; full_name: string; email: string; active_jobs: number; robots?: { id: number; code: string; status: Robot['status']; supported_pen_categories?: string[] | null }[] }[]>('/manager/technicians')).map((x) => ({
    id: x.id, fullName: x.full_name, email: x.email, activeJobs: x.active_jobs, robots: (x.robots ?? []).map((r) => ({ id: r.id, code: r.code, status: r.status, pens: r.supported_pen_categories ?? null })),
  }))

