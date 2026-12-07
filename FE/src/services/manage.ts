import { api, apiFile } from './api'
import { num } from './orders'

/** Manager only: materials, stock, compatibility, writing templates, handwriting styles, robots and the versioned price list (`/manager/*`). */

export type PenCategory = 'BALLPOINT' | 'GEL' | 'FINELINER' | 'FOUNTAIN' | 'BRUSH' | 'MARKER'
export const PEN_CATEGORIES: PenCategory[] = ['BALLPOINT', 'GEL', 'FINELINER', 'FOUNTAIN', 'BRUSH', 'MARKER']
export const SURFACES = ['PLAIN', 'ART', 'GLOSSY', 'COATED', 'CARD', 'OTHER'] as const
export const TEMPLATE_KINDS = ['TYPOGRAPHY', 'CALLIGRAPHY', 'SINGLE_LINE_FONT'] as const

export interface StockChange {
  mode: 'ADD' | 'SET'
  quantity: number
  reason: string
}

// ---------- papers ----------

/** 0041: the class a paper is filed under; the sizes are the nominal sheet standing up (width × height, mm). */
export const PAPER_SIZES = ['A4', 'A5', 'A6', 'A7', 'A8', 'B5', 'B6', 'DL', 'SQ150'] as const
export const PAPER_SIZE_MM: Record<string, [number, number]> = {
  A4: [210, 297], A5: [148, 210], A6: [105, 148], A7: [74, 105], A8: [52, 74], B5: [176, 250], B6: [125, 176], DL: [99, 210], SQ150: [150, 150],
}
export type Orientation = 'PORTRAIT' | 'LANDSCAPE'
/** A measured side may be up to this much larger than the class (the backend's `SHEET_SIZE_NOT_IN_CLASS`). */
export const SHEET_SLACK_MM = 10
/** The shortest side the robot writes on (the backend's `sheet_key`); the longest sheet is an A4. */
export const SHEET_MIN_MM = 30

/** The printed sheet as the Manager measured it (mm): margins off the decoration and, on a ruled sheet, the lines. */
export interface PaperWriting {
  marginTop: number | null
  marginBottom: number | null
  marginLeft: number | null
  marginRight: number | null
  firstLine: number | null
  linePitch: number | null
}

export interface AdminPaper {
  id: number
  code: string
  name: string
  gsm: number
  surface: string
  size: string
  orientation: Orientation
  /** Measured size as written on, null when not measured (the class's nominal size is used). */
  sheetW: number | null
  sheetH: number | null
  /** The sheet the sketch and the robot use: its name and [width, height] in mm. */
  sheet: string
  sheetMm: [number, number] | null
  measured: boolean
  writing: PaperWriting
  unitPrice: number
  stock: number
  active: boolean
  /** The product photo the customer sees, and the flat picture of one sheet the sketch is drawn on. */
  imageUrl: string | null
  faceUrl: string | null
}

interface RawPaper {
  id: number; code: string; name: string; gsm: number; surface: string; size: string; unit_price: string; stock_qty: number; is_active: boolean
  orientation?: Orientation; sheet_width_mm?: string | null; sheet_height_mm?: string | null; sheet?: string; sheet_mm?: number[]; sheet_measured?: boolean
  specs?: Record<string, { value?: unknown } | undefined> | null
  image_url?: string | null; face_url?: string | null
}
const specNum = (p: RawPaper, key: string): number | null => {
  const v = p.specs?.[key]?.value
  return typeof v === 'number' ? v : typeof v === 'string' && v !== '' && !Number.isNaN(Number(v)) ? Number(v) : null
}
const toPaper = (p: RawPaper): AdminPaper => ({
  id: p.id, code: p.code, name: p.name, gsm: p.gsm, surface: p.surface, size: p.size, orientation: p.orientation ?? 'PORTRAIT',
  sheetW: num(p.sheet_width_mm), sheetH: num(p.sheet_height_mm), sheet: p.sheet ?? p.size,
  sheetMm: p.sheet_mm?.length === 2 ? [p.sheet_mm[0], p.sheet_mm[1]] : null, measured: !!p.sheet_measured,
  writing: {
    marginTop: specNum(p, 'margin_top_mm'), marginBottom: specNum(p, 'margin_bottom_mm'), marginLeft: specNum(p, 'margin_left_mm'),
    marginRight: specNum(p, 'margin_right_mm'), firstLine: specNum(p, 'first_line_mm'), linePitch: specNum(p, 'line_pitch_mm'),
  },
  unitPrice: num(p.unit_price) ?? 0, stock: p.stock_qty, active: p.is_active,
  imageUrl: p.image_url ?? null, faceUrl: p.face_url ?? null,
})

/** `writing` of `POST` / `PATCH /manager/papers` (0041): only the values given; the ruling goes as a pair. */
export interface WritingBody {
  margin_top_mm?: number; margin_bottom_mm?: number; margin_left_mm?: number; margin_right_mm?: number; first_line_mm?: number; line_pitch_mm?: number
}
export interface SheetBody {
  size: string
  orientation: Orientation
  sheet_width_mm?: number
  sheet_height_mm?: number
  writing?: WritingBody
}

export const adminPapers = async () => (await api<RawPaper[]>('/manager/papers')).map(toPaper)
/** `code` is left to the backend (PAP-<size>-001). */
export const createPaper = async (b: SheetBody & { name: string; gsm: number; surface: string; unit_price: number; stock_qty?: number }) =>
  toPaper(await api<RawPaper>('/manager/papers', { method: 'POST', body: b }))
export const patchPaper = async (id: number, b: Partial<SheetBody & { name: string; gsm: number; surface: string; unit_price: number; is_active: boolean; clear_measured_size: boolean }>) =>
  toPaper(await api<RawPaper>(`/manager/papers/${id}`, { method: 'PATCH', body: b }))
export const stockPaper = async (id: number, b: StockChange) => toPaper(await api<RawPaper>(`/manager/papers/${id}/stock`, { method: 'POST', body: b }))
/** `PUT` with the file as the body replaces the picture, `null` takes it off. */
export const setPaperPicture = async (id: number, slot: 'image' | 'face', file: File | null) =>
  toPaper(await api<RawPaper>(`/manager/papers/${id}/${slot}`, file ? { method: 'PUT', body: file } : { method: 'DELETE' }))
/** 2026-12-05: only while nothing points at it (orders, receipts, profiles...); otherwise `409 IN_USE`. */
export const deletePaper = (id: number) => api<void>(`/manager/papers/${id}`, { method: 'DELETE' })

// ---------- pens ----------

export interface AdminPen {
  id: number
  code: string
  name: string
  category: PenCategory
  widthMm: number
  surcharge: number
  stock: number
  active: boolean
  fTarget: number
  fMin: number
  fMax: number
  fHard: number
  vMax: number
  /** The force band is the preset of the pen's category, not measured on this pen (`specs.force_profile = PRESET`). */
  presetForce: boolean
}

interface RawPen {
  id: number; code: string; name: string; category: PenCategory; stroke_width_mm: string; surcharge: string; stock_qty: number; is_active: boolean
  f_target_n: string; f_min_n: string; f_max_n: string; f_hard_n: string; v_max_mm_s: string
  specs?: Record<string, { value?: unknown } | undefined> | null
}
const toPen = (p: RawPen): AdminPen => ({
  id: p.id, code: p.code, name: p.name, category: p.category, widthMm: num(p.stroke_width_mm) ?? 0, surcharge: num(p.surcharge) ?? 0, stock: p.stock_qty,
  active: p.is_active, fTarget: num(p.f_target_n) ?? 0, fMin: num(p.f_min_n) ?? 0, fMax: num(p.f_max_n) ?? 0, fHard: num(p.f_hard_n) ?? 0, vMax: num(p.v_max_mm_s) ?? 0,
  presetForce: p.specs?.force_profile?.value === 'PRESET',
})

/** Pens whose category has no force preset in the backend (`PEN_PRESET_MISSING`): the force band must be typed. */
export const PEN_NO_PRESET: PenCategory[] = ['BRUSH', 'MARKER']

export const adminPens = async () => (await api<RawPen[]>('/manager/pens')).map(toPen)
/** `code` is left to the backend (PEN-GEL-001...); the force band and speed too, unless all four forces are given. */
export const createPen = async (b: {
  name: string; category: PenCategory; stroke_width_mm: number; surcharge: number; stock_qty?: number
  f_target_n?: number; f_min_n?: number; f_max_n?: number; f_hard_n?: number; v_max_mm_s?: number
}) => toPen(await api<RawPen>('/manager/pens', { method: 'POST', body: b }))
export const patchPen = async (id: number, b: Partial<{ name: string; category: PenCategory; stroke_width_mm: number; surcharge: number; is_active: boolean }>) =>
  toPen(await api<RawPen>(`/manager/pens/${id}`, { method: 'PATCH', body: b }))
export const stockPen = async (id: number, b: StockChange) => toPen(await api<RawPen>(`/manager/pens/${id}/stock`, { method: 'POST', body: b }))
export const deletePen = (id: number) => api<void>(`/manager/pens/${id}`, { method: 'DELETE' })

// ---------- inks ----------

export interface AdminInk {
  id: number
  penId: number
  name: string
  hex: string | null
  unitPrice: number
  stock: number
  active: boolean
}

interface RawInk { id: number; pen_type_id: number; name: string; hex_code: string | null; unit_price: string; stock_qty: number; is_active: boolean }
const toInk = (i: RawInk): AdminInk => ({ id: i.id, penId: i.pen_type_id, name: i.name, hex: i.hex_code, unitPrice: num(i.unit_price) ?? 0, stock: i.stock_qty, active: i.is_active })

export const adminInks = async (penId?: number) => (await api<RawInk[]>(`/manager/inks${penId ? `?pen_id=${penId}` : ''}`)).map(toInk)
export const createInk = async (penId: number, b: { name: string; hex_code: string | null; unit_price: number; stock_qty?: number }) =>
  toInk(await api<RawInk>(`/manager/pens/${penId}/inks`, { method: 'POST', body: b }))
export const patchInk = async (id: number, b: Partial<{ name: string; hex_code: string | null; unit_price: number; is_active: boolean }>) =>
  toInk(await api<RawInk>(`/manager/inks/${id}`, { method: 'PATCH', body: b }))
export const stockInk = async (id: number, b: StockChange) => toInk(await api<RawInk>(`/manager/inks/${id}/stock`, { method: 'POST', body: b }))
export const deleteInk = (id: number) => api<void>(`/manager/inks/${id}`, { method: 'DELETE' })

// ---------- compatibility ----------

export interface Compat {
  paperId: number
  penId: number
  compatible: boolean
  note: string | null
}

export const adminCompat = async (): Promise<Compat[]> =>
  (await api<{ paper_type_id: number; pen_type_id: number; is_compatible: boolean; note: string | null }[]>('/manager/compatibility')).map((c) => ({
    paperId: c.paper_type_id, penId: c.pen_type_id, compatible: c.is_compatible, note: c.note,
  }))
export const setCompat = (paperId: number, penId: number, compatible: boolean, note?: string) =>
  api(`/manager/compatibility/${paperId}/${penId}`, { method: 'PUT', body: { is_compatible: compatible, ...(note ? { note } : {}) } })

// ---------- templates and styles ----------

export interface AdminTemplate {
  id: number
  code: string
  name: string
  kind: string
  fontUri: string
  active: boolean
}

interface RawTemplate { id: number; code: string; name: string; kind: string; font_uri: string; is_active: boolean }
const toTemplate = (x: RawTemplate): AdminTemplate => ({ id: x.id, code: x.code, name: x.name, kind: x.kind, fontUri: x.font_uri, active: x.is_active })

export const adminTemplates = async () => (await api<RawTemplate[]>('/manager/templates')).map(toTemplate)
/** A font a new template may use (2026-11-30: picked from a list, no font_uri to type). */
export interface FontOption { fontUri: string; source: 'hershey' | 'outline'; name: string; kind: string; usedBy: number }
export const templateFonts = async (): Promise<FontOption[]> =>
  (await api<{ font_uri: string; source: 'hershey' | 'outline'; name: string; kind: string; used_by: number }[]>('/manager/templates/fonts'))
    .map((x) => ({ fontUri: x.font_uri, source: x.source, name: x.name, kind: x.kind, usedBy: x.used_by }))
export const createTemplate = async (b: { name: string; kind: string; font_uri: string }) =>
  toTemplate(await api<RawTemplate>('/manager/templates', { method: 'POST', body: b }))
export const patchTemplate = async (id: number, b: Partial<{ name: string; kind: string; font_uri: string; is_active: boolean }>) =>
  toTemplate(await api<RawTemplate>(`/manager/templates/${id}`, { method: 'PATCH', body: b }))
export const deleteTemplate = (id: number) => api<void>(`/manager/templates/${id}`, { method: 'DELETE' })

export interface StyleRow {
  id: number
  ownerId: number
  name: string
  status: string
  coverage: number | null
  rightToUse: boolean
  createdAt: string
}

export const adminStyles = async (status = 'PENDING_REVIEW'): Promise<StyleRow[]> =>
  (await api<{ id: number; owner_id: number; name: string; status: string; coverage_pct: string | null; right_to_use_confirmed: boolean; created_at: string }[]>(
    `/manager/styles?status=${status}`,
  )).map((s) => ({ id: s.id, ownerId: s.owner_id, name: s.name, status: s.status, coverage: num(s.coverage_pct), rightToUse: s.right_to_use_confirmed, createdAt: s.created_at }))
/** One box of a style's sample sheet as the server read it; strokes in x-height units from the box's baseline, y down. */
export interface ReviewCell {
  cell: string
  pageNo: number
  char: string
  status: 'OK' | 'EMPTY' | 'OVERFLOW' | 'NOISY' | 'MARKS_UNCLEAR' | 'INCOMPLETE'
  strokes: [number, number][][]
  rejected: boolean
  /** The neighbouring character the box looks written for (the writer slipped a box), or null. */
  like: string | null
  /** The customer said the flagged box is written right. */
  writerConfirmed: boolean
}
export interface StyleReview {
  id: number
  name: string
  status: string
  coveragePct: number
  missing: string[]
  pagesTotal: number
  box: { boxMm: number; baselineMm: number; xHeightMm: number }
  cells: ReviewCell[]
}
interface RawReview {
  id: number; name: string; status: string; coverage_pct: number; missing: string[]; pages_total: number
  box: { box_mm: number; baseline_mm: number; x_height_mm: number }
  cells: { cell: string; page_no: number; char: string; status: ReviewCell['status']; strokes: [number, number][][]; rejected: boolean; like?: string | null; writer_confirmed?: boolean }[]
}
const toReview = (r: RawReview): StyleReview => ({
  id: r.id, name: r.name, status: r.status, coveragePct: r.coverage_pct, missing: r.missing, pagesTotal: r.pages_total,
  box: { boxMm: r.box.box_mm, baselineMm: r.box.baseline_mm, xHeightMm: r.box.x_height_mm },
  cells: r.cells.map((c) => ({ cell: c.cell, pageNo: c.page_no, char: c.char, status: c.status, strokes: c.strokes, rejected: c.rejected, like: c.like ?? null, writerConfirmed: !!c.writer_confirmed })),
})
/** Every box of a style's sheet (`GET /manager/styles/{id}`). */
export const styleReview = async (id: number) => toReview(await api<RawReview>(`/manager/styles/${id}`))
/** Drops (or takes back) one box before approving; only while the style waits for review. */
export const setStyleSample = async (id: number, cell: string, rejected: boolean) =>
  toReview(await api<RawReview>(`/manager/styles/${id}/samples/${cell}`, { method: 'PUT', body: { rejected } }))
/** The box as photographed (or drawn), as an object URL. */
export const styleCellImage = async (id: number, cell: string) => URL.createObjectURL((await apiFile(`/manager/styles/${id}/cells/${cell}.png`)).blob)
/** A sentence written with the style before approving (`POST /manager/styles/{id}/preview`). */
export const previewStyleAdmin = async (id: number, text: string) => {
  const r = await api<{ text: string; missing: string[]; width_mm: number; height_mm: number; strokes: [number, number][][] }>(
    `/manager/styles/${id}/preview`, { method: 'POST', body: { text: text.trim() || null } })
  return { text: r.text, missing: r.missing, widthMm: r.width_mm, heightMm: r.height_mm, strokes: r.strokes }
}
export const approveStyle = (id: number) => api(`/manager/styles/${id}/approve`, { method: 'POST' })
export const rejectStyle = (id: number, reason: string) => api(`/manager/styles/${id}/reject`, { method: 'POST', body: { reason } })

// ---------- robots ----------

export interface AdminRobot {
  id: number
  code: string
  type: string
  station: string | null
  status: 'AVAILABLE' | 'BUSY' | 'MAINTENANCE' | 'BROKEN'
  simulated: boolean
  penCategories: PenCategory[]
  note: string | null
  affectedJobs: number[]
}

interface RawRobot {
  id: number; code: string; robot_type: string; station: string | null; status: AdminRobot['status']; is_simulated: boolean
  supported_pen_categories: PenCategory[] | null; note: string | null; affected_job_ids?: number[]
}
const toRobot = (r: RawRobot): AdminRobot => ({
  id: r.id, code: r.code, type: r.robot_type, station: r.station, status: r.status, simulated: r.is_simulated,
  penCategories: r.supported_pen_categories ?? [], note: r.note, affectedJobs: r.affected_job_ids ?? [],
})

export const adminRobots = async () => (await api<RawRobot[]>('/manager/robots')).map(toRobot)
export const createRobot = async (b: { code?: string; station?: string | null; status?: AdminRobot['status']; supported_pen_categories?: PenCategory[] | null; note?: string | null }) =>
  toRobot(await api<RawRobot>('/manager/robots', { method: 'POST', body: b }))
export const patchRobot = async (id: number, b: Partial<{ station: string | null; status: AdminRobot['status']; supported_pen_categories: PenCategory[] | null; note: string | null }>) =>
  toRobot(await api<RawRobot>(`/manager/robots/${id}`, { method: 'PATCH', body: b }))

// ---------- price list ----------

export interface PriceList {
  version: number
  active: boolean
  uOt1: number; uOt2: number; uOt3: number
  wMin: number
  sOt1: number; sOt2: number; sOt3: number
  kSimple: number; kMedium: number; kComplex: number
  tiers: { minQty: number; pct: number }[]
  minDepositPct: number
  adjustThresholdPct: number
  canvasMmPerChar: number
  note: string | null
  createdAt: string
}

interface RawPrice {
  version: number; is_active: boolean; u_ot1: string; u_ot2: string; u_ot3: string; w_min: string; s_ot1: string; s_ot2: string; s_ot3: string
  k_simple: string; k_medium: string; k_complex: string; discount_tiers: { min_qty: number; pct: string | number }[]
  p_min_pct: string; adjust_threshold_pct: string; canvas_mm_per_char: string; note: string | null; created_at: string
}
const toPrice = (p: RawPrice): PriceList => ({
  version: p.version, active: p.is_active, uOt1: num(p.u_ot1) ?? 0, uOt2: num(p.u_ot2) ?? 0, uOt3: num(p.u_ot3) ?? 0, wMin: num(p.w_min) ?? 0,
  sOt1: num(p.s_ot1) ?? 0, sOt2: num(p.s_ot2) ?? 0, sOt3: num(p.s_ot3) ?? 0, kSimple: num(p.k_simple) ?? 1, kMedium: num(p.k_medium) ?? 1, kComplex: num(p.k_complex) ?? 1,
  tiers: p.discount_tiers.map((t) => ({ minQty: t.min_qty, pct: Number(t.pct) })), minDepositPct: num(p.p_min_pct) ?? 50,
  adjustThresholdPct: num(p.adjust_threshold_pct) ?? 15, canvasMmPerChar: num(p.canvas_mm_per_char) ?? 0, note: p.note, createdAt: p.created_at,
})

export const priceVersions = async () => (await api<RawPrice[]>('/manager/pricing-config/versions')).map(toPrice)
/** Sends only the fields that changed; the backend copies the rest and makes version N+1 active. */
export const savePrice = async (b: Record<string, unknown>) => toPrice(await api<RawPrice>('/manager/pricing-config', { method: 'POST', body: b }))

// ---------- stock in and out (migration 0033) ----------

export type ItemKind = 'PAPER' | 'PEN' | 'INK'
export type MoveKind = 'RECEIPT' | 'ISSUE' | 'RETURN' | 'ADJUST'

export interface StockItem {
  kind: ItemKind
  id: number
  code: string | null
  name: string
  spec: string
  unit: string
  hex: string | null
  active: boolean
  stock: number
  min: number
  kept: number
  free: number
  status: 'OK' | 'LOW' | 'SHORT'
}
interface RawStockItem {
  item_kind: ItemKind; item_id: number; code: string | null; name: string; spec: string; unit: string; hex_code: string | null
  is_active: boolean; stock_qty: number; min_qty: number; kept_for_jobs: number; free: number; status: 'OK' | 'LOW' | 'SHORT'
}
export const stockOverview = async (): Promise<StockItem[]> =>
  (await api<RawStockItem[]>('/manager/stock')).map((r) => ({
    kind: r.item_kind, id: r.item_id, code: r.code, name: r.name, spec: r.spec, unit: r.unit, hex: r.hex_code, active: r.is_active,
    stock: r.stock_qty, min: r.min_qty, kept: r.kept_for_jobs, free: r.free, status: r.status,
  }))

export interface ReceiptLine { item_kind: ItemKind; item_id: number; quantity: number }
export interface Receipt {
  id: number
  code: string | null
  supplier: string | null
  receivedOn: string
  created: boolean
  lines: { kind: ItemKind; id: number; name: string; quantity: number; after: number }[]
}
interface RawReceipt {
  id: number; code: string | null; supplier: string | null; received_on: string; created: boolean
  lines: { item_kind: ItemKind; item_id: number; name: string; quantity: number; stock_after: number }[]
}
/** `client_ref` is made once per open form: sending the same form twice returns the first receipt (`created: false`). */
export const createReceipt = async (b: { supplier?: string | null; received_on?: string | null; note?: string | null; client_ref: string; lines: ReceiptLine[] }): Promise<Receipt> => {
  const r = await api<RawReceipt>('/manager/stock/receipts', { method: 'POST', body: b })
  return {
    id: r.id, code: r.code, supplier: r.supplier, receivedOn: r.received_on, created: r.created,
    lines: r.lines.map((l) => ({ kind: l.item_kind, id: l.item_id, name: l.name, quantity: l.quantity, after: l.stock_after })),
  }
}

export interface StockMove {
  id: number
  kind: MoveKind
  itemKind: ItemKind
  itemId: number
  itemName: string
  unit: string
  quantity: number
  after: number
  shortfall: number
  jobId: number | null
  receiptCode: string | null
  actor: string | null
  reason: string | null
  at: string
}
interface RawMove {
  id: number; kind: MoveKind; item_kind: ItemKind; item_id: number; item_name: string; unit: string; quantity: number; stock_after: number
  shortfall: number; job_id: number | null; receipt_code: string | null; actor_name: string | null; reason: string | null; created_at: string
}
export const stockMoves = async (q: { kind?: MoveKind; item_kind?: ItemKind; page?: number; page_size?: number } = {}) => {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(q)) if (v !== undefined) p.set(k, String(v))
  const r = await api<{ items: RawMove[]; total: number; page: number; page_size: number }>(`/manager/stock/movements?${p}`)
  return {
    total: r.total, page: r.page, pageSize: r.page_size,
    items: r.items.map((m): StockMove => ({
      id: m.id, kind: m.kind, itemKind: m.item_kind, itemId: m.item_id, itemName: m.item_name, unit: m.unit, quantity: m.quantity,
      after: m.stock_after, shortfall: m.shortfall, jobId: m.job_id, receiptCode: m.receipt_code, actor: m.actor_name, reason: m.reason, at: m.created_at,
    })),
  }
}

/** Minimum level of one item (null = the backend default when creating). */
export const setMinQty = (kind: ItemKind, id: number, min: number) =>
  api(kind === 'PAPER' ? `/manager/papers/${id}` : kind === 'PEN' ? `/manager/pens/${id}` : `/manager/inks/${id}`, { method: 'PATCH', body: { min_qty: min } })
