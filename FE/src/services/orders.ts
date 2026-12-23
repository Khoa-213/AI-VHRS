import { API_BASE, ApiError, api } from './api'
import type { PickupHours } from '../utils/pickupSlots'
import { currentLang, type Lang, type TFn } from '../i18n'
import { localizeOrderPolicy } from '../utils/privacy'

/**
 * Customer side of the order API: catalog, estimate, draft editing, submit,
 * privacy, quotation and the (mock) deposit. Shapes follow the backend
 * (`BE/docs/FE_API_GUIDE.md`, Swagger at /docs). Decimals arrive as strings
 * and are converted to numbers here, once.
 */

// ---------- enums ----------

export type OrderType = 'OT1_COPY_RESTORE' | 'OT2_LEARNED_STYLE' | 'OT3_TEMPLATE'

export type OrderStatus =
  | 'DRAFT'
  | 'SUBMITTED'
  | 'NEED_INFO'
  | 'REJECTED'
  | 'ACCEPTED'
  | 'AWAITING_PRIVACY'
  | 'QUOTED'
  | 'AWAITING_DEPOSIT'
  | 'CONFIRMED'
  | 'AWAITING_ACCEPTANCE'
  | 'AWAITING_FINAL_PAYMENT'
  | 'READY_TO_DELIVER'
  | 'DELIVERING'
  | 'COMPLETED'
  | 'CANCELLED'

export type ProductionStatus =
  | 'NOT_STARTED'
  | 'PENDING_SCHEDULE'
  | 'SCHEDULED'
  | 'PREPARING'
  | 'WRITING'
  | 'PAUSED'
  | 'FAILED'
  | 'WRITTEN'
  | 'PHOTO_UPLOADED'
  | 'REWRITE_REQUIRED'
  | 'FINISHED'

export type InputKind = 'ORIGINAL_IMAGE' | 'HANDWRITING_SAMPLE' | 'TEXT_CONTENT' | 'CANVAS'
export type Alignment = 'LEFT' | 'CENTER' | 'RIGHT' | 'JUSTIFY'
export type Gateway = 'VNPAY' | 'MOMO' | 'PAYOS'
export type DeliveryMethod = 'DELIVERY' | 'PICKUP'
export type Carrier = 'GHN' | 'GHTK'

/** Statuses in which the customer can still change the order. */
export const EDITABLE: OrderStatus[] = ['DRAFT', 'NEED_INFO']

/** Statuses that will change by themselves, so the order page keeps asking. */
export const WAITING: OrderStatus[] = ['SUBMITTED', 'ACCEPTED', 'AWAITING_DEPOSIT', 'CONFIRMED']

// ---------- catalog ----------

export interface Paper {
  id: number
  code: string
  name: string
  gsm: number
  surface: string
  size: string
  unitPrice: number
  /** Public photo supplied by the workshop; absent on older catalog responses. */
  imageUrl: string | null
  /** Flat picture of one sheet, the one the sketch is drawn on (`face_url`, BE 7z-15); null: none. */
  faceUrl: string | null
  /** Colour of the sheet, #RRGGBB (`tone_hex`); null: not entered. */
  toneHex: string | null
  /** The sheet has printed lines the text stands on (`writing.line_pitch_mm`). */
  ruled: boolean
}

export interface Pen {
  id: number
  code: string
  name: string
  category: string
  strokeWidthMm: number
  surcharge: number
}

export interface Ink {
  id: number
  penId: number
  name: string
  hex: string | null
  unitPrice: number
}

export interface Template {
  id: number
  code: string
  name: string
  kind: string
  /** The template's stored sample picture (public address), drawn from the robot's own strokes; null when it has none. */
  previewUrl: string | null
}

export const num = (s: string | number | null | undefined): number | null => (s === null || s === undefined || s === '' ? null : Number(s))

export interface RawPaper {
  id: number; code: string; name: string; gsm: number; surface: string; size: string; unit_price: string; image_url?: string | null
  face_url?: string | null; tone_hex?: string | null; writing?: { line_pitch_mm?: number | null } | null
}
export interface RawPen { id: number; code: string; name: string; category: string; stroke_width_mm: string; surcharge: string }
export interface RawInk { id: number; pen_type_id: number; name: string; hex_code: string | null; unit_price: string }
export interface RawTemplate { id: number; code: string; name: string; kind: string; preview_url?: string | null }

/** The catalog's shapes (`/catalog/*`, also in an assistant answer's `catalog`) as the screens use them. */
export const toPaper = (p: RawPaper): Paper => ({
  id: p.id, code: p.code, name: p.name, gsm: p.gsm, surface: p.surface, size: p.size,
  unitPrice: num(p.unit_price) ?? 0, imageUrl: p.image_url ?? null,
  faceUrl: p.face_url ?? null, toneHex: p.tone_hex ?? null, ruled: !!p.writing?.line_pitch_mm,
})
export const toPen = (p: RawPen): Pen => ({
  id: p.id, code: p.code, name: p.name, category: p.category,
  strokeWidthMm: num(p.stroke_width_mm) ?? 0, surcharge: num(p.surcharge) ?? 0,
})
export const toInk = (i: RawInk): Ink => ({ id: i.id, penId: i.pen_type_id, name: i.name, hex: i.hex_code, unitPrice: num(i.unit_price) ?? 0 })
export const toTemplate = (x: RawTemplate): Template => ({ id: x.id, code: x.code, name: x.name, kind: x.kind, previewUrl: storedPreview(x.preview_url) })

export const getPapers = async (): Promise<Paper[]> => (await api<RawPaper[]>('/catalog/papers', { auth: false })).map(toPaper)

export const getPens = async (paperId?: number | null): Promise<Pen[]> =>
  (await api<RawPen[]>(`/catalog/pens${paperId ? `?paper_id=${paperId}` : ''}`, { auth: false })).map(toPen)

export const getInks = async (penId: number): Promise<Ink[]> => (await api<RawInk[]>(`/catalog/pens/${penId}/inks`, { auth: false })).map(toInk)

export const getTemplates = async (): Promise<Template[]> => (await api<RawTemplate[]>('/catalog/templates', { auth: false })).map(toTemplate)

/**
 * The address of a template's stored sample. A template without a stored picture gets the backend's own preview route:
 * relative (`/api/v1/...`) when the backend has no PUBLIC_BASE_URL, so it is put on the API's address, and asked cut to
 * the words like every card picture.
 */
function storedPreview(url: string | null | undefined): string | null {
  if (!url) return null
  const abs = url.startsWith('/api/v1/') ? `${API_BASE}${url.slice('/api/v1'.length)}` : url
  return /\/catalog\/templates\/\d+\/preview$/.test(abs) ? `${abs}?fit=text` : abs
}

/**
 * PNG preview of a template with the customer's own words (the endpoint caps the text at 200 characters). Every picture
 * the backend draws comes from the strokes the robot follows, with no stroke-start dots (2026-11-27).
 */
export const templatePreviewUrl = (id: number, text: string) =>
  `${API_BASE}/catalog/templates/${id}/preview?text=${encodeURIComponent((text.trim() || 'Nét Việt').slice(0, 200))}`

/**
 * The small picture of a writing style: the first line of the customer's words, cut to the words themselves
 * (`fit=text`), so the card shows letters and not an almost empty sheet.
 */
export const templateCardUrl = (id: number, text: string) => {
  const line = (text.trim().split('\n')[0] || 'Nét Việt').slice(0, 40)
  return `${API_BASE}/catalog/templates/${id}/preview?fit=text&text=${encodeURIComponent(line)}`
}

/** Sheet sizes the preview can draw. */
export type SheetSize = 'A4' | 'A5' | 'A6'
/** `layout` of a text input: placement on the sheet, line spacing and the styles of parts of the text. */
export type TextLayout = Record<string, unknown>

/**
 * PNG preview that also follows the alignment, the letter height, the placement on the sheet (`layout`: margins, top /
 * middle / bottom, line spacing) and the sheet size (`POST /catalog/templates/{id}/preview`, public): the first page, as
 * the robot would write it. The plain GET above ignores all of these.
 * With `materials` (any of paper, pen, ink) the page is drawn like the order's sketch: on that paper (its picture or its
 * colour, its own size, its printed lines), with that pen's line and that ink, and without the faint margin frame.
 */
export interface PreviewMaterials {
  paperId: number | null
  penId: number | null
  inkId: number | null
}

/** One sheet of the previewed words, and how many sheets the words take (`X-Page-Count`). */
export interface StyledPreview {
  blob: Blob
  pages: number
}

export async function fetchStyledPreview(
  id: number, text: string, alignment: Alignment | null, fontSizeMm: number | null, signal: AbortSignal,
  layout: TextLayout | null = null, paperSize: SheetSize = 'A5', materials: PreviewMaterials | null = null, page = 1,
): Promise<StyledPreview> {
  const res = await fetch(`${API_BASE}/catalog/templates/${id}/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    signal,
    body: JSON.stringify({
      text: (text.trim() ? text : 'Nét Việt').slice(0, 2000),      // not trimmed: the layout's offsets count from the first character
      alignment: alignment ?? 'CENTER',
      paper_size: paperSize,
      ...(materials?.paperId ? { paper_type_id: materials.paperId } : {}),
      ...(materials?.penId ? { pen_type_id: materials.penId } : {}),
      ...(materials?.inkId ? { ink_color_id: materials.inkId } : {}),
      ...(layout ? { layout } : {}),
      ...(fontSizeMm && fontSizeMm >= 4 && fontSizeMm <= 100 ? { font_size_mm: fontSizeMm } : {}),
      ...(page > 1 ? { page } : {}),
    }),
  })
  if (!res.ok) {
    // The backend's own code (FONT_TOO_LARGE, UNSUPPORTED_CHARS, INVALID_LAYOUT) says what the customer has to change.
    const body = await res.json().catch(() => null) as { error?: { code?: string; message?: string; details?: unknown } } | null
    throw new ApiError(res.status, body?.error?.code ?? `HTTP_${res.status}`, body?.error?.message ?? `preview ${res.status}`, body?.error?.details)
  }
  // A backend that does not say (older than 2026-12-10) draws the first page only.
  const pages = Number(res.headers.get('X-Page-Count'))
  return { blob: await res.blob(), pages: Number.isInteger(pages) && pages > 0 ? pages : 1 }
}

// ---------- estimate ----------

export interface Estimate {
  charsMin: number
  charsMax: number
  priceMin: number
  priceMax: number
  minDepositPct: number
  basis: string
  materialsPriced: boolean
}

interface RawEstimate {
  chars_min: number; chars_max: number; price_min: string; price_max: string
  min_deposit_pct: string; basis: string; materials_priced: boolean
}

export async function estimate(body: {
  order_type: OrderType
  quantity: number
  paper_type_id?: number | null
  pen_type_id?: number | null
  ink_color_id?: number | null
  text?: string | null
  order_id?: number | null
}): Promise<Estimate> {
  const r = await api<RawEstimate>('/pricing/estimate', { method: 'POST', body })
  return {
    charsMin: r.chars_min, charsMax: r.chars_max,
    priceMin: num(r.price_min) ?? 0, priceMax: num(r.price_max) ?? 0,
    minDepositPct: num(r.min_deposit_pct) ?? 50, basis: r.basis, materialsPriced: r.materials_priced,
  }
}

// ---------- orders ----------

export interface Point { x: number; y: number; p: number }
export interface Stroke { points: Point[] }
export interface CanvasData {
  strokes: Stroke[]
  width_mm?: number
  height_mm?: number
}

/** Why the backend warns about a photo (`quality_result.issues`). UNKNOWN: a warning stored before the reasons were named. */
export type PhotoIssue = 'BLURRY' | 'TOO_DARK' | 'TOO_BRIGHT' | 'LOW_CONTRAST' | 'NO_WRITING' | 'UNKNOWN'
const PHOTO_ISSUES: PhotoIssue[] = ['BLURRY', 'TOO_DARK', 'TOO_BRIGHT', 'LOW_CONTRAST', 'NO_WRITING']

/** What is wrong with an uploaded photo, in the backend's order; empty when it raised no warning. */
export function photoIssues(input: { quality: Record<string, unknown> | null; qualityWarning: boolean }): PhotoIssue[] {
  if (!input.qualityWarning) return []
  const raw = input.quality?.issues
  const named = Array.isArray(raw) ? PHOTO_ISSUES.filter((code) => raw.includes(code)) : []
  return named.length ? named : ['UNKNOWN']
}

/**
 * Why a photo cannot be used for the restoration (photo gate, owner 2026-12-01, `quality_result.blocking`). Unlike the
 * warnings above, the backend refuses to send the order (`ORDER_INCOMPLETE` with `PHOTO_UNUSABLE`) and to restore from it
 * until the photo is removed. Empty when the photo is usable or the Admin switched the gate off.
 */
export type PhotoBlock =
  | 'NO_WRITING' | 'TOO_SMALL' | 'TOO_BLURRY' | 'MOTION_BLUR' | 'PIXELATED'
  // 2026-12-03: one of the five criteria that the system's check AND the AI both found (`quality_result.ai_blocking`)
  | 'BLURRY' | 'TOO_DARK' | 'TOO_BRIGHT' | 'LOW_CONTRAST'
const PHOTO_BLOCKS: PhotoBlock[] = [
  'NO_WRITING', 'TOO_SMALL', 'TOO_BLURRY', 'MOTION_BLUR', 'PIXELATED', 'BLURRY', 'TOO_DARK', 'TOO_BRIGHT', 'LOW_CONTRAST',
]

export function photoBlocking(input: { quality: Record<string, unknown> | null }): PhotoBlock[] {
  const raw = input.quality?.blocking
  return Array.isArray(raw) ? PHOTO_BLOCKS.filter((code) => raw.includes(code)) : []
}

/**
 * What the AI saw on a photo (owner 2026-12-03, `BE/docs/FE_API_GUIDE.md` 7z-22): one sentence per issue code, in the language in use.
 * Empty when the customer did not tick the box, the check is off or the AI found nothing. A suggestion: only what the system's
 * check found as well stops the order (it is then in `photoBlocking`).
 */
export function photoAiNotes(input: { quality: Record<string, unknown> | null }, t: (key: string) => string): string[] {
  const ai = input.quality?.ai as { status?: string; issues?: unknown; issue_texts?: unknown } | undefined
  if (!ai || ai.status !== 'CHECKED') return []
  // Worded from the codes in the language in use; the backend's `issue_texts` are Vietnamese only.
  const codes = Array.isArray(ai.issues) ? ai.issues.filter((x): x is string => typeof x === 'string') : []
  if (codes.length) return codes.map((c) => (t(`co.ai.issue.${c}`) === `co.ai.issue.${c}` ? t('co.restore.note.other') : t(`co.ai.issue.${c}`)))
  return Array.isArray(ai.issue_texts) && ai.issue_texts.length ? [t('co.restore.note.other')] : []
}

/** The AI took part for this photo: the customer ticked the box before the upload AND the AI answered. Its answer then
 *  goes into the restoration (`restored` of the sketch says what came of it). Without it the system restores alone. */
export function photoAiAnswered(input: { quality: Record<string, unknown> | null }): boolean {
  const ai = input.quality?.ai as { status?: string } | undefined
  return input.quality?.ai_consent === true && ai?.status === 'CHECKED'
}

export interface OrderInput {
  id: number
  kind: InputKind
  sortOrder: number
  mime: string | null
  size: number | null
  /** Quality check of an uploaded photo (set once the upload is confirmed). */
  quality: Record<string, unknown> | null
  rotation: number
  cropBox: Record<string, unknown> | null
  qualityWarning: boolean
  text: string | null
  templateId: number | null
  /** OT-2: the customer's own approved handwriting the words are written with (`handwriting_style_id`). */
  styleId: number | null
  fontSizeMm: number | null
  alignment: Alignment | null
  /** Placement on the sheet, line spacing and styles of parts of the text, as the backend stores them. */
  layout: TextLayout | null
  canvas: CanvasData | null
  /** Temporary link to the stored file; only the workshop endpoints send it. */
  fileUrl: string | null
}

export type RestorationMode = 'FAITHFUL' | 'ASSISTED'

export interface Order {
  id: number
  code: string
  type: OrderType
  status: OrderStatus
  production: ProductionStatus
  paperId: number | null
  penId: number | null
  inkId: number | null
  workshopSuggest: boolean
  /** OT-1: ASSISTED lets the workshop redraw strokes with AI and fill what is missing. A null from the backend is FAITHFUL. */
  restorationMode: RestorationMode
  quantity: number
  charCount: number | null
  estMin: number | null
  estMax: number | null
  total: number | null
  depositPct: number | null
  depositAmount: number | null
  note: string | null
  infoRequestNote: string | null
  rejectReason: string | null
  rejectNote: string | null
  eta: string | null
  savedAt: string
  submittedAt: string | null
  createdAt: string
  inputs: OrderInput[]
  warnings: string[]
  deliveryMethod: DeliveryMethod | null
  /** DELIVERY: the whole address; PICKUP: only `receiver` and `phone`. */
  deliveryAddress: Partial<DeliveryAddress> | null
  pickupStart: string | null
  pickupEnd: string | null
  /** An order waiting to be collected whose customer was called: after this moment it is cancelled, nothing is given back. */
  pickupCancelAt: string | null
  shippingCarrier: Carrier | null
  shippingService: string | null
  shippingEta: string | null
  completedAt: string | null
  receivedConfirmedAt: string | null
}

export interface RawInput {
  id: number; kind: InputKind; sort_order: number; mime_type: string | null; file_size_bytes: number | null
  quality_result: Record<string, unknown> | null; is_quality_warning: boolean
  rotation_deg?: number | null; crop_box?: Record<string, unknown> | null
  text_content: string | null; template_id: number | null; handwriting_style_id?: number | null; font_size_mm: string | null
  alignment: Alignment | null; canvas_data: CanvasData | null; file_url?: string | null
  layout?: TextLayout | null
}

export interface RawOrder {
  id: number; code: string; order_type: OrderType; order_status: OrderStatus; production_status: ProductionStatus
  paper_type_id: number | null; pen_type_id: number | null; ink_color_id: number | null
  workshop_suggest_materials: boolean; quantity: number; char_count: number | null
  estimated_price_min: string | null; estimated_price_max: string | null
  total_amount?: string | null; deposit_pct?: string | null; deposit_amount?: string | null
  restoration_mode?: RestorationMode | null
  customer_note: string | null; info_request_note: string | null; reject_reason: string | null; reject_note: string | null
  eta: unknown; last_saved_at: string; submitted_at: string | null; created_at: string
  inputs?: RawInput[]; warnings?: string[]
  delivery_method?: DeliveryMethod | null; delivery_address?: Partial<DeliveryAddress> | null
  pickup_slot_start?: string | null; pickup_slot_end?: string | null; pickup_cancel_at?: string | null
  completed_at?: string | null; received_confirmed_at?: string | null
  shipping_carrier?: Carrier | null; shipping_service_code?: string | null; shipping_eta?: string | null
}

export const toInput = (i: RawInput): OrderInput => ({
  id: i.id, kind: i.kind, sortOrder: i.sort_order, mime: i.mime_type, size: i.file_size_bytes,
  quality: i.quality_result, qualityWarning: i.is_quality_warning, rotation: i.rotation_deg ?? 0, cropBox: i.crop_box ?? null,
  text: i.text_content, templateId: i.template_id, styleId: i.handwriting_style_id ?? null, fontSizeMm: num(i.font_size_mm), alignment: i.alignment,
  layout: i.layout ?? null,
  canvas: i.canvas_data, fileUrl: i.file_url ?? null,
})

export const toOrder = (o: RawOrder): Order => ({
  id: o.id, code: o.code, type: o.order_type, status: o.order_status, production: o.production_status,
  paperId: o.paper_type_id, penId: o.pen_type_id, inkId: o.ink_color_id,
  workshopSuggest: o.workshop_suggest_materials, restorationMode: o.restoration_mode ?? 'FAITHFUL', quantity: o.quantity, charCount: o.char_count,
  estMin: num(o.estimated_price_min), estMax: num(o.estimated_price_max),
  total: num(o.total_amount), depositPct: num(o.deposit_pct), depositAmount: num(o.deposit_amount),
  note: o.customer_note, infoRequestNote: o.info_request_note, rejectReason: o.reject_reason, rejectNote: o.reject_note,
  eta: typeof o.eta === 'string' ? o.eta : null,
  savedAt: o.last_saved_at, submittedAt: o.submitted_at, createdAt: o.created_at,
  inputs: (o.inputs ?? []).map(toInput), warnings: o.warnings ?? [],
  deliveryMethod: o.delivery_method ?? null, deliveryAddress: o.delivery_address ?? null,
  pickupStart: o.pickup_slot_start ?? null, pickupEnd: o.pickup_slot_end ?? null, pickupCancelAt: o.pickup_cancel_at ?? null,
  completedAt: o.completed_at ?? null, receivedConfirmedAt: o.received_confirmed_at ?? null,
  shippingCarrier: o.shipping_carrier ?? null, shippingService: o.shipping_service_code ?? null, shippingEta: o.shipping_eta ?? null,
})

export interface Page<T> {
  items: T[]
  total: number
  page: number
  pageSize: number
}

/** Every status except DRAFT: what the order history shows. */
export const SENT: OrderStatus[] = [
  'SUBMITTED', 'NEED_INFO', 'REJECTED', 'ACCEPTED', 'AWAITING_PRIVACY', 'QUOTED', 'AWAITING_DEPOSIT', 'CONFIRMED',
  'AWAITING_ACCEPTANCE', 'AWAITING_FINAL_PAYMENT', 'READY_TO_DELIVER', 'DELIVERING', 'COMPLETED', 'CANCELLED',
]

export async function listOrders(opts: { status?: OrderStatus | OrderStatus[]; page?: number; pageSize?: number } = {}): Promise<Page<Order>> {
  const q = new URLSearchParams()
  for (const st of [opts.status ?? []].flat()) q.append('status', st)
  q.set('page', String(opts.page ?? 1))
  q.set('page_size', String(opts.pageSize ?? 20))
  const r = await api<{ items: RawOrder[]; total: number; page: number; page_size: number }>(`/orders?${q}`)
  return { items: r.items.map(toOrder), total: r.total, page: r.page, pageSize: r.page_size }
}

export const getOrder = async (id: number): Promise<Order> => toOrder(await api<RawOrder>(`/orders/${id}`))

export const createOrder = async (type: OrderType, quantity = 1): Promise<Order> =>
  toOrder(await api<RawOrder>('/orders', { method: 'POST', body: { order_type: type, quantity } }))

export interface OrderPatch {
  order_type?: OrderType
  paper_type_id?: number | null
  pen_type_id?: number | null
  ink_color_id?: number | null
  workshop_suggest_materials?: boolean
  quantity?: number
  customer_note?: string | null
  restoration_mode?: RestorationMode
}

export const patchOrder = async (id: number, patch: OrderPatch): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}`, { method: 'PATCH', body: patch }))

export const deleteOrder = (id: number) => api(`/orders/${id}`, { method: 'DELETE' })

// ---------- inputs ----------

export async function putText(
  id: number,
  body: {
    text_content: string; template_id?: number | null; font_size_mm?: number | null; alignment?: Alignment | null
    /** OT-2: write with this approved style of the customer's instead of a template (7y, O3). */
    handwriting_style_id?: number | null
    /** Replaces the stored layout. Without it (and without `keep_layout`) the backend clears the formatting. */
    layout?: TextLayout | null
    /** No `layout` sent: the stored one follows the new text (styles stay on the characters that were kept). */
    keep_layout?: boolean
  },
): Promise<OrderInput> {
  return toInput(await api<RawInput>(`/orders/${id}/inputs/text`, { method: 'PUT', body }))
}

export async function putCanvas(id: number, canvas: CanvasData): Promise<OrderInput> {
  return toInput(await api<RawInput>(`/orders/${id}/inputs/canvas`, { method: 'PUT', body: { canvas_data: canvas } }))
}

export const deleteInput = (orderId: number, inputId: number) => api(`/orders/${orderId}/inputs/${inputId}`, { method: 'DELETE' })

export const ACCEPTED_UPLOADS = ['image/jpeg', 'image/png', 'application/pdf']
export const MAX_UPLOAD_MB = 20
/** What the file pickers offer: any photo (turned into JPEG by `prepareUpload` when needed) and PDF. */
export const UPLOAD_PICKER_ACCEPT = 'image/*,.heic,.heif,application/pdf'

/** The real type from the first bytes, the way the server checks it; null when it is not JPEG, PNG or PDF. */
async function sniffUpload(file: Blob): Promise<string | null> {
  const b = new Uint8Array(await file.slice(0, 8).arrayBuffer())
  if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return 'image/jpeg'
  if ([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a].every((v, i) => b[i] === v)) return 'image/png'
  if (String.fromCharCode(...b.slice(0, 5)) === '%PDF-') return 'application/pdf'
  return null
}

/**
 * The server takes only real JPEG, PNG or PDF. A JPEG or PNG with a wrong or missing type gets the right one; a photo in
 * another format the browser can open (WEBP, GIF, BMP, AVIF, HEIC in Safari) is redrawn as JPEG. Null when it is neither.
 */
export async function prepareUpload(file: File): Promise<File | null> {
  const real = await sniffUpload(file)
  if (real) return real === file.type ? file : new File([file], file.name, { type: real })
  try {
    const bmp = await createImageBitmap(file)
    const canvas = document.createElement('canvas')
    canvas.width = bmp.width
    canvas.height = bmp.height
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    ctx.fillStyle = '#fff'                                   // JPEG has no transparency: paper white under it
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(bmp, 0, 0)
    bmp.close()
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, 'image/jpeg', 0.92))
    return blob ? new File([blob], `${file.name.replace(/\.[^.]+$/, '') || 'photo'}.jpg`, { type: 'image/jpeg' }) : null
  } catch {
    return null
  }
}

/** Whether the AI check of photos is on, and the sentence shown with the box above the upload area (7z-22). */
export interface AiPhotoCheckInfo { available: boolean; consentText: string; providers: string[] }
export async function getAiPhotoCheckInfo(): Promise<AiPhotoCheckInfo> {
  const r = await api<{ available: boolean; consent_text: string; providers?: string[] }>('/orders/ai-photo-check/info')
  return { available: r.available, consentText: r.consent_text, providers: r.providers ?? [] }
}

/**
 * Three steps: ask for a signed link, PUT the file straight to storage (no token), then confirm. With `aiConsent` (the box
 * above the upload area is ticked) the AI looks at the photo during the confirm, so it takes a few seconds longer.
 */
export async function uploadOriginal(orderId: number, file: File, aiConsent = false): Promise<OrderInput> {
  const ticket = await api<{ input_id: number; upload_url: string; method: string }>(`/orders/${orderId}/inputs/upload-url`, {
    method: 'POST',
    body: { kind: 'ORIGINAL_IMAGE', mime_type: file.type, size_bytes: file.size },
  })
  let res: Response
  try {
    res = await fetch(ticket.upload_url, { method: ticket.method || 'PUT', headers: { 'Content-Type': file.type }, body: file })
  } catch (e) {
    throw new ApiError(0, 'NETWORK', e instanceof Error ? e.message : 'Network error')
  }
  if (!res.ok) throw new ApiError(res.status, 'UPLOAD_FAILED', `Upload failed (${res.status})`)
  return toInput(await api<RawInput>(`/orders/${orderId}/inputs/${ticket.input_id}/confirm`, {
    method: 'POST', body: { ai_consent: aiConsent },
  }))
}

/** Temporary link (10 minutes) to a stored original. */
export async function getInputFileUrl(orderId: number, inputId: number): Promise<string> {
  const r = await api<{ url?: string; download_url?: string }>(`/orders/${orderId}/inputs/${inputId}/file`)
  return r.url ?? r.download_url ?? ''
}

// ---------- submit, cancel ----------

/** `confirmRightToUse`: an OT-2 order (BR-23), the customer confirms the handwriting is theirs to use. */
export const submitOrder = async (id: number, confirmRightToUse = false): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/submit`, { method: 'POST', body: { terms_accepted: true, confirm_right_to_use: confirmRightToUse } }))

export const provideInfo = async (id: number, confirmRightToUse = false): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/provide-info`, { method: 'POST', body: { terms_accepted: true, confirm_right_to_use: confirmRightToUse } }))

export const cancelOrder = async (id: number, reason: string): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/cancel`, { method: 'POST', body: { reason } }))

// ---------- privacy and quotation ----------

export interface PrivacyPolicy {
  language?: Lang
  version: string
  title: string | null
  body: string
}

export const getPrivacyPolicy = async (language: Lang, t: TFn): Promise<PrivacyPolicy> => {
  const policy = await api<PrivacyPolicy>('/privacy-policy', { auth: false })
  return localizeOrderPolicy(policy, language, t)
}

export const decidePrivacy = async (id: number, accept: boolean): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/privacy`, { method: 'POST', body: { accept } }))

export interface QuotationLine {
  option: number
  item: string
  calc: string
  amount: number
}

export interface QuotationOption {
  option: number
  paper: string
  pen: string
  ink: string
  total: number
  minDeposit: number
}

export interface Quotation {
  id: number
  version: number
  status: string
  lines: QuotationLine[]
  options: QuotationOption[]
  chosenOption: number | null
  charCount: number
  quantity: number
  finalTotal: number
  minDepositPct: number
  eta: string | null
  validUntil: string | null
  pdfUrl: string | null
  note: string
  sketch: {
    /** Sent back as `sketch_id` when approving, so the server refuses an approval of a sketch that changed meanwhile. */
    id: number | null
    version: number
    /** The sketch JPEGs the customer decides on (one per page, links last 10 minutes). */
    imageUrls: string[]
    approachNote: string | null
    estimatedWritingSec: number | null
    similarity: number | null
    /** Restoration only: parts redrawn, uncertain or guessed compared with the customer's photo. */
    redrawnParts: number
  } | null
}

interface RawQuotation {
  id: number; version: number; status: string
  line_items: { option?: number; item?: string; calc?: string; amount?: number | string }[]
  options: { option: number; paper: string; pen: string; ink: string; total: number; min_deposit: number }[]
  chosen_option: number | null; char_count: number; quantity: number
  final_total: string; min_deposit_pct: string; eta: string | null; valid_until: string | null
  pdf_url: string | null; note: string
  sketch: {
    id?: number | null; version: number; image_urls?: string[]; preview_urls: string[]; approach_note: string | null
    estimated_writing_sec: number | null; similarity_score: string | null; region_counts?: Record<string, number>
  } | null
}

export async function getQuotation(id: number): Promise<Quotation> {
  const q = await api<RawQuotation>(`/orders/${id}/quotation`)
  return {
    id: q.id, version: q.version, status: q.status,
    lines: q.line_items.map((l) => ({ option: l.option ?? 1, item: l.item ?? '', calc: l.calc ?? '', amount: Number(l.amount ?? 0) })),
    options: q.options.map((o) => ({ option: o.option, paper: o.paper, pen: o.pen, ink: o.ink, total: o.total, minDeposit: o.min_deposit })),
    chosenOption: q.chosen_option, charCount: q.char_count, quantity: q.quantity,
    finalTotal: num(q.final_total) ?? 0, minDepositPct: num(q.min_deposit_pct) ?? 50,
    eta: q.eta, validUntil: q.valid_until, pdfUrl: q.pdf_url, note: q.note,
    sketch: q.sketch && {
      id: q.sketch.id ?? null, version: q.sketch.version, imageUrls: q.sketch.image_urls?.length ? q.sketch.image_urls : q.sketch.preview_urls, approachNote: q.sketch.approach_note,
      estimatedWritingSec: q.sketch.estimated_writing_sec, similarity: num(q.sketch.similarity_score),
      redrawnParts: (q.sketch.region_counts?.RESTORED ?? 0) + (q.sketch.region_counts?.INFERRED ?? 0),
    },
  }
}

export const requestChanges = async (id: number, note: string): Promise<void> => {
  await api(`/orders/${id}/quotation/request-changes`, { method: 'POST', body: { note } })
}

export const approveQuotation = async (id: number, body: { option?: number; deposit_pct?: number; sketch_id?: number }): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/quotation/approve`, { method: 'POST', body }))

// ---------- deposit ----------

/** `MOCK` moves no money; `SANDBOX` is the gateway's test environment; `LIVE` is real money. */
export type PayMode = 'MOCK' | 'SANDBOX' | 'LIVE'

export interface GatewayInfo {
  gateway: Gateway
  mode: PayMode
  enabled: boolean
}

/** payOS: who receives the transfer and what it must say. */
export interface BankTransfer {
  bin: string | null
  accountNumber: string | null
  accountName: string | null
  amount: number
  content: string | null
}

export interface Payment {
  id: number
  type: string
  amount: number
  status: string
  gateway: Gateway
  mode: PayMode
  /** Money landed on a cancelled payment or with the wrong amount: the workshop has to refund it. */
  needsRefund: boolean
  /** For such money: DUE = not refunded yet, IN_PROGRESS = the workshop opened the refund, DONE = sent back. */
  refundState: 'DUE' | 'IN_PROGRESS' | 'DONE' | null
  createdAt: string
  /** SANDBOX / LIVE, while PENDING: the gateway's page the customer is sent to. */
  payUrl: string | null
  payUrlExpiresAt: string | null
  /** payOS, while PENDING: the bank details of the VietQR transfer. */
  bank: BankTransfer | null
}

export interface RawPayment {
  id: number; type?: string; amount: string; status: string; gateway: Gateway; mode?: string
  needs_refund?: boolean; refund_state?: 'DUE' | 'IN_PROGRESS' | 'DONE' | null
  created_at: string; pay_url?: string | null; pay_url_expires_at?: string | null
  bank?: { bin: string | null; account_number: string | null; account_name: string | null; amount: number | string; content: string | null } | null
}

export const toPayment = (p: RawPayment): Payment => ({
  id: p.id, type: p.type ?? 'DEPOSIT', amount: num(p.amount) ?? 0, status: p.status, gateway: p.gateway,
  mode: (p.mode ?? 'MOCK') as PayMode, needsRefund: !!p.needs_refund,
  // a backend from before `refund_state` existed: flagged money counts as still owed
  refundState: p.needs_refund ? (p.refund_state ?? 'DUE') : null, createdAt: p.created_at,
  payUrl: p.pay_url ?? null, payUrlExpiresAt: p.pay_url_expires_at ?? null,
  bank: p.bank ? {
    bin: p.bank.bin, accountNumber: p.bank.account_number, accountName: p.bank.account_name,
    amount: num(p.bank.amount) ?? 0, content: p.bank.content,
  } : null,
})

/** Gateways the server can take right now; only `enabled` ones are offered. */
export const getGateways = () => api<GatewayInfo[]>('/payments/gateways')

/** Asks the gateway itself about a PENDING payment when its webhook is late. Not for MOCK payments. */
export const refreshPayment = (paymentId: number) =>
  api<{ result: string; status: string; order_status: OrderStatus | null }>(`/payments/${paymentId}/refresh`, { method: 'POST' })

export const startDeposit = async (id: number, gateway: Gateway): Promise<Payment> =>
  toPayment(await api<RawPayment>(`/orders/${id}/payments/deposit`, { method: 'POST', body: { gateway } }))

/** One gateway checkout settles the remaining balance and shipping together. */
export async function startFinalPayment(id: number, gateway: Gateway, expectedTotal: number) {
  const r = await api<{ payment_required: boolean; total_due: string; order_status: OrderStatus; payments: RawPayment[] }>(
    `/orders/${id}/payments/final`, { method: 'POST', body: { gateway, expected_total: expectedTotal } },
  )
  return { required: r.payment_required, total: Number(r.total_due), payments: r.payments.map(toPayment) }
}

export const mockCheckout = (paymentId: number, result: 'SUCCESS' | 'FAILED') =>
  api<{ result: string; status: string; order_status: OrderStatus }>(`/payments/${paymentId}/mock-checkout`, {
    method: 'POST',
    body: { result },
  })

export const listPayments = async (id: number): Promise<Payment[]> => {
  const r = await api<RawPayment[] | { items: RawPayment[] }>(`/orders/${id}/payments`)
  return (Array.isArray(r) ? r : r.items).map(toPayment)
}

// ---------- product photos and acceptance ----------

export type PhotoKind = 'OVERALL' | 'CLOSE_UP' | 'OTHER'
export type RewriteReason = 'WORKSHOP_ERROR' | 'DIFFERS_FROM_SKETCH'

/** Statuses in which the written product has photos the customer can see. */
export const HAS_PRODUCT_PHOTOS: OrderStatus[] = ['AWAITING_ACCEPTANCE', 'AWAITING_FINAL_PAYMENT', 'READY_TO_DELIVER', 'DELIVERING', 'COMPLETED']

export interface ProductPhotos {
  /** QC-passed photos of the latest writing, through signed links that last 30 minutes. */
  photos: { id: number; kind: PhotoKind; url: string | null }[]
  sketchUrl: string | null
  acceptanceDueAt: string | null
  canAccept: boolean
  canRewrite: boolean
  /** May the workshop show photos of this piece on the home page: null = not answered (= no). */
  showcaseConsent: boolean | null
}

export async function getProductPhotos(id: number): Promise<ProductPhotos> {
  const r = await api<{
    photos: { id: number; kind: PhotoKind; url: string | null }[]
    sketch_preview_url: string | null; acceptance_due_at: string | null; can_accept: boolean; can_request_rewrite: boolean
    showcase_consent?: boolean | null
  }>(`/orders/${id}/product-photos`)
  return {
    photos: r.photos.map((p) => ({ id: p.id, kind: p.kind, url: p.url })),
    sketchUrl: r.sketch_preview_url, acceptanceDueAt: r.acceptance_due_at, canAccept: r.can_accept, canRewrite: r.can_request_rewrite,
    showcaseConsent: r.showcase_consent ?? null,
  }
}

/**
 * `PUT /orders/{id}/showcase-consent` (`BE/docs/FE_API_GUIDE.md` 7o-2): yes or no to photos of this piece on the home page,
 * from `AWAITING_ACCEPTANCE` on, changeable at any time. A no hides every post of the order at once (`hiddenPosts`).
 */
export async function setShowcaseConsent(id: number, allow: boolean): Promise<{ consent: boolean | null; hiddenPosts: number }> {
  const r = await api<{ showcase_consent: boolean | null; hidden_post_ids: number[] }>(`/orders/${id}/showcase-consent`, { method: 'PUT', body: { allow } })
  return { consent: r.showcase_consent, hiddenPosts: r.hidden_post_ids?.length ?? 0 }
}

export const acceptProduct = async (id: number): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/accept`, { method: 'POST' }))

export const requestRewrite = async (id: number, reason_code: RewriteReason, note: string): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/rewrite`, { method: 'POST', body: { reason_code, note } }))

// ---------- delivery or pick-up (after acceptance, before the final payment) ----------

/** A delivery address as the backend takes and stores it: province and ward codes from `services/locations.ts` (GHN, two levels). */
export interface DeliveryAddress {
  receiver: string
  phone: string
  street: string
  province_code: string
  ward_code: string
  province_name?: string
  ward_name?: string
  /** Addresses saved before the two-level catalogue may still carry these; the backend ignores them. */
  district_code?: string
  district_name?: string
  label?: string
}

export interface ShippingService {
  carrier: Carrier
  code: string
  name: string
  fee: number
  /** (G − D) + this fee: what the customer pays at once. */
  totalDue: number
  eta: string | null
  /** The carrier's API is off or failed, so the price comes from the workshop's table. */
  fallback: boolean
  /** MOCK | SANDBOX | LIVE | FALLBACK */
  mode: string
}

export interface DeliveryQuote {
  paperSize: string
  packageType: string
  /** G − D: the rest of the order, before shipping. */
  balance: number
  /** The delivery price shown in `options` comes from the fallback table. */
  fallback: boolean
  options: Record<DeliveryMethod, { fee: number; totalDue: number }>
  chosen: DeliveryMethod | null
  services: ShippingService[]
  chosenService: ShippingService | null
  /** The workshop's opening hours, for the pick-up slots; null from an older backend or when the setting is broken. */
  pickupHours: PickupHours | null
}

interface RawService {
  carrier: Carrier; service_code: string; service_name: string; fee: string; total_due: string
  eta: string | null; is_fallback_fee: boolean; mode: string
}

interface RawQuote {
  paper_size: string; package_type: string; balance: string; is_fallback_fee: boolean
  options: Record<DeliveryMethod, { fee: string; total_due: string }>
  chosen: DeliveryMethod | null; services: RawService[]; chosen_service: RawService | null
  pickup_hours?: { days: number[]; start: string; end: string; utc_offset_min: number } | null
}

const toService = (s: RawService): ShippingService => ({
  carrier: s.carrier, code: s.service_code, name: s.service_name, fee: num(s.fee) ?? 0, totalDue: num(s.total_due) ?? 0,
  eta: s.eta, fallback: s.is_fallback_fee, mode: s.mode,
})

const toQuote = (r: RawQuote): DeliveryQuote => ({
  paperSize: r.paper_size, packageType: r.package_type, balance: num(r.balance) ?? 0, fallback: r.is_fallback_fee,
  options: {
    DELIVERY: { fee: num(r.options.DELIVERY.fee) ?? 0, totalDue: num(r.options.DELIVERY.total_due) ?? 0 },
    PICKUP: { fee: num(r.options.PICKUP.fee) ?? 0, totalDue: num(r.options.PICKUP.total_due) ?? 0 },
  },
  chosen: r.chosen, services: r.services.map(toService), chosenService: r.chosen_service && toService(r.chosen_service),
  pickupHours: r.pickup_hours
    ? { days: r.pickup_hours.days, start: r.pickup_hours.start, end: r.pickup_hours.end, utcOffsetMin: r.pickup_hours.utc_offset_min }
    : null,
})

/** Both ways of receiving, for the address saved on the order (none yet: the table price only). */
export const getDeliveryQuote = async (id: number): Promise<DeliveryQuote> =>
  toQuote(await api<RawQuote>(`/orders/${id}/delivery-quote`))

/** The carriers' services and prices for an address that is not saved yet. Changes nothing. */
export const previewDeliveryQuote = async (id: number, address: DeliveryAddress): Promise<DeliveryQuote> =>
  toQuote(await api<RawQuote>(`/orders/${id}/delivery-quote`, { method: 'POST', body: { address } }))

export type DeliveryChoice =
  | { method: 'DELIVERY'; address: DeliveryAddress; carrier: Carrier; service_code: string }
  | { method: 'PICKUP'; pickup_slot_start: string; pickup_slot_end: string; contact_phone: string; receiver?: string }

/** Saves how the customer receives the order. Cancels a final payment still open, since its amount was for the old choice. */
export const chooseDelivery = async (id: number, choice: DeliveryChoice): Promise<Order> =>
  toOrder(await api<RawOrder>(`/orders/${id}/delivery`, { method: 'PUT', body: choice }))

// ---------- errors ----------

/** Backend error codes that have their own translated text (keys live under `err.`). */
const ERROR_KEYS: Record<string, string> = {
  // OT-2: the customer's own handwriting (7y)
  INVALID_STYLE: 'err.styleInvalid',
  STYLE_UNAVAILABLE: 'err.styleInvalid',
  RIGHT_TO_USE_REQUIRED: 'err.rightToUse',
  TOO_MANY_DRAFT_STYLES: 'err.tooManyDraftStyles',
  STYLE_NOT_DRAFT: 'err.styleNotDraft',
  SHEET_PAGES_MISSING: 'err.sheetPagesMissing',
  SHEET_CORNERS_NOT_FOUND: 'err.sheetCorners',
  SHEET_PAGE_UNREADABLE: 'err.sheetUnreadable',
  SHEET_PAGE_MISMATCH: 'err.sheetMismatch',
  INVALID_STROKES: 'err.invalidStrokes',
  // 7z-16: paper sheet, pen preset, password, announcements
  SHEET_SIZE_NOT_IN_CLASS: 'err.sheetNotInClass',
  SHEET_LARGER_THAN_SIZE: 'err.sheetNotInClass',
  PAPER_SHEET_IN_USE: 'err.paperSheetInUse',
  MARGINS_TOO_LARGE: 'err.marginsTooLarge',
  RULING_OFF_SHEET: 'err.rulingOffSheet',
  PEN_PRESET_MISSING: 'err.penPresetMissing',
  PASSWORD_CHANGE_REQUIRED: 'err.passwordChangeRequired',
  SAME_PASSWORD: 'err.samePassword',
  TOO_MANY_EMAIL_RECIPIENTS: 'err.tooManyEmailRecipients',
  TIMEOUT: 'auth.err.timeout',
  INVALID_PERIOD: 'err.invalidPeriod',
  PERIOD_TOO_LONG: 'err.periodTooLong',
  INVALID_GROUP: 'err.invalidGroup',
  ALERT_NOT_FOUND: 'err.alertNotFound',
  RED_ALERT_PROTECTED: 'err.redAlertProtected',
  ALERT_CODE_NOT_FOUND: 'err.alertCodeNotFound',
  REVIEW_NOT_FOUND: 'err.reviewNotFound',
  REVIEW_EXISTS: 'err.reviewExists',
  REVIEW_HIDDEN: 'err.reviewHidden',
  REVIEW_EDIT_CLOSED: 'err.reviewEditClosed',
  ORDER_NOT_COMPLETED: 'err.orderNotCompleted',
  PHOTO_NOT_UPLOADED: 'err.photoNotUploaded',
  COMMENT_TOO_LONG: 'err.commentTooLong',
  LOCATIONS_UNAVAILABLE: 'err.locationsUnavailable',
  PROVINCE_NOT_FOUND: 'err.provinceNotFound',
  DRAFT_NOT_FOUND: 'stu.err.DRAFT_NOT_FOUND',
  DRAFT_CLOSED: 'stu.err.DRAFT_CLOSED',
  NOTHING_TO_UNDO: 'stu.err.NOTHING_TO_UNDO',
  NOTHING_TO_REDO: 'stu.err.NOTHING_TO_REDO',
  FIELD_NOT_FOR_MODE: 'stu.err.FIELD_NOT_FOR_MODE',
  TOO_MANY_DRAFTS: 'stu.err.TOO_MANY_DRAFTS',
  DRAFT_HISTORY_FULL: 'stu.err.DRAFT_HISTORY_FULL',
  WATERMARK_MANDATORY_OT1: 'stu.err.WATERMARK_MANDATORY_OT1',
  PDF_NOT_SUPPORTED_AI: 'stu.err.PDF_NOT_SUPPORTED_AI',
  AI_CONSENT_REQUIRED: 'stu.err.AI_CONSENT_REQUIRED',
  AI_UNAVAILABLE: 'stu.err.AI_UNAVAILABLE',
  AI_DISABLED: 'stu.err.AI_DISABLED',
  AI_BUDGET_EXHAUSTED: 'stu.err.AI_BUDGET_EXHAUSTED',
  AI_DAILY_LIMIT: 'stu.err.AI_DAILY_LIMIT',
  AI_TURN_IN_PROGRESS: 'oa.err.AI_TURN_IN_PROGRESS',
  STALE_REVISION: 'oa.err.STALE_REVISION',
  SKETCH_OUTDATED: 'oa.err.SKETCH_OUTDATED',
  SKETCH_HAS_EDITS: 'oa.err.SKETCH_HAS_EDITS',
  PROPOSAL_STALE: 'oa.err.PROPOSAL_STALE',
  PROPOSAL_NOT_PENDING: 'oa.err.PROPOSAL_NOT_PENDING',
  PROPOSAL_NOT_FOUND: 'oa.err.PROPOSAL_NOT_FOUND',
  TOO_MANY_SESSIONS: 'oa.err.TOO_MANY_SESSIONS',
  SESSION_NOT_FOUND: 'oa.err.SESSION_NOT_FOUND',
  CERTIFICATE_NOT_FOUND: 'vf.err.CERTIFICATE_NOT_FOUND',
  NETWORK: 'auth.err.network',
  RATE_LIMITED: 'auth.err.rate',
  VALIDATION_ERROR: 'auth.err.validation',
  UPLOAD_FAILED: 'err.uploadFailed',
  ORDER_INCOMPLETE: 'err.incomplete',
  PHOTO_UNUSABLE: 'err.photoUnusable',
  ORDER_NOT_FOUND: 'err.notFound',
  STATE_CONFLICT: 'err.stateConflict',
  ORDER_TYPE_SUSPENDED: 'err.typeSuspended',
  ORDER_TYPE_LOCKED: 'err.typeLocked',
  ORDER_TYPE_HAS_INPUTS: 'err.typeHasInputs',
  ORDER_NOT_EDITABLE: 'err.notEditable',
  ORDER_NOT_DRAFT: 'err.alreadySent',
  ORDER_NOT_NEED_INFO: 'err.notNeedInfo',
  ORDER_IS_DRAFT: 'err.isDraft',
  TERMS_NOT_ACCEPTED: 'err.termsNotAccepted',
  PEN_INCOMPATIBLE: 'err.penIncompatible',
  INK_REQUIRES_PEN: 'err.inkNeedsPen',
  INVALID_PAPER: 'err.invalidPaper',
  INVALID_PEN: 'err.invalidPen',
  INVALID_INK: 'err.invalidInk',
  FILE_TOO_LARGE: 'err.fileTooLarge',
  TOO_MANY_FILES: 'err.tooManyFiles',
  INVALID_FILE: 'err.invalidFile',
  INVALID_IMAGE: 'err.invalidImage',
  INVALID_CROP: 'err.invalidCrop',
  UPLOAD_NOT_FOUND: 'err.uploadNotFound',
  STORAGE_NOT_CONFIGURED: 'err.storage',
  STORAGE_UNAVAILABLE: 'err.storage',
  TEMPLATE_REQUIRED: 'err.templateRequired',
  INVALID_TEMPLATE: 'err.templateInvalid',
  EMPTY_TEXT: 'err.emptyText',
  EMPTY_CANVAS: 'err.emptyCanvas',
  INPUT_KIND_NOT_ALLOWED: 'err.inputKind',
  PRIVACY_REQUIRED: 'err.privacyRequired',
  PRIVACY_NOT_PENDING: 'err.privacyNotPending',
  QUOTATION_NOT_OPEN: 'err.quotationClosed',
  QUOTATION_EXPIRED: 'err.quotationClosed',
  QUOTATION_NOT_FOUND: 'err.quotationNotFound',
  INVALID_DEPOSIT: 'err.invalidDeposit',
  OPTION_REQUIRED: 'err.option',
  INVALID_OPTION: 'err.option',
  NOTE_REQUIRED: 'err.noteRequired',
  DEPOSIT_NOT_EXPECTED: 'err.depositState',
  DEPOSIT_ALREADY_PAID: 'err.depositState',
  GATEWAY_NOT_CONFIGURED: 'err.gatewayOff',
  GATEWAY_UNAVAILABLE: 'err.gatewayDown',
  GATEWAY_REJECTED: 'err.gatewayRejected',
  NOT_A_MOCK_PAYMENT: 'err.notMock',
  TEST_PAYMENTS_DISABLED: 'err.testPaymentsOff',
  ORDER_CANCEL_UNSUPPORTED: 'err.cancelUnsupported',
  JOB_RUNNING: 'err.jobRunning',
  CANCEL_AFTER_WRITING_STARTED: 'err.cancelAfterWriting',
  REFUND_ACCOUNT_REQUIRED: 'err.refundAccountRequired',
  REFUND_NOT_PENDING: 'err.refundNotPending',
  REFUND_EXISTS: 'err.refundExists',
  ETA_NOT_EDITABLE: 'err.etaNotEditable',
  ETA_IN_PAST: 'err.etaInPast',
  ETA_TOO_FAR: 'err.etaTooFar',
  ETA_UNCHANGED: 'err.etaUnchanged',
  FORBIDDEN: 'err.forbidden',
  NOT_AUTHENTICATED: 'err.notSignedIn',
  ORDER_NOT_CLAIMED: 'err.notClaimed',
  ORDER_NOT_SUBMITTED: 'err.notSubmitted',
  ORDER_CLOSED: 'err.orderClosed',
  ALREADY_ASSIGNED: 'err.alreadyAssigned',
  STAFF_REQUIRED: 'err.staffRequired',
  INVALID_STAFF: 'err.invalidStaff',
  ORDER_NOT_ACCEPTED: 'err.notAccepted',
  NO_STROKES_FOUND: 'err.noStrokes',
  IMAGE_TOO_NOISY: 'err.tooNoisy',
  UNSUPPORTED_CHARS: 'err.unsupportedChars',
  TEXT_TOO_LONG: 'err.textTooLong',
  FONT_TOO_LARGE: 'err.fontTooLarge',
  CANVAS_OUT_OF_PAPER: 'err.canvasOut',
  AI_TYPE_UNSUPPORTED: 'err.aiUnsupported',
  SKETCH_REQUIRED: 'err.sketchRequired',
  SKETCH_CHANGED: 'err.sketchChanged',
  QUOTATION_ALREADY_OPEN: 'err.quotationOpen',
  QUOTATION_LOCKED: 'err.quotationLocked',
  QUOTATION_NOT_SENDABLE: 'err.quotationNotSendable',
  OPTIONS_REQUIRED: 'err.optionsRequired',
  MATERIALS_MISSING: 'err.materialsMissing',
  INVALID_MATERIALS: 'err.invalidMaterials',
  REASON_REQUIRED: 'err.reasonRequired',
  INVALID_AMOUNT: 'err.invalidAmount',
  ADJUST_NOT_ALLOWED_MULTI_OPTION: 'err.adjustMulti',
  NOTHING_TO_APPROVE: 'err.nothingToApprove',
  APPROVAL_PENDING: 'err.approvalPending',
  PDF_NOT_AVAILABLE: 'err.pdfMissing',
  PRICING_NOT_CONFIGURED: 'err.pricingMissing',
  EMPTY_MESSAGE: 'err.emptyMessage',
  MESSAGE_TOO_LONG: 'err.messageTooLong',
  TOO_MANY_ATTACHMENTS: 'err.tooManyAttachments',
  INVALID_ATTACHMENT: 'err.invalidAttachment',
  ATTACHMENT_NOT_UPLOADED: 'err.invalidAttachment',
  UNSUPPORTED_FILE: 'err.fileType',
  SLOT_CONFLICT: 'err.slotConflict',
  ROBOT_UNAVAILABLE: 'err.robotUnavailable',
  ROBOT_NOT_SUITABLE: 'err.robotNotSuitable',
  ROBOT_NOT_ASSIGNED: 'err.robotNotAssigned',
  TECHNICIAN_HAS_NO_ROBOT: 'err.techNoRobot',
  ROBOT_HAS_ACTIVE_JOBS: 'err.robotHasJobs',
  INVALID_TECHNICIAN: 'err.invalidTechnician',
  ROBOT_NOT_SELECTED: 'err.robotNotSelected',
  OUTSIDE_WORKING_HOURS: 'err.outsideHours',
  SLOT_IN_PAST: 'err.slotPast',
  SLOT_TOO_SOON: 'err.slotSoon',
  JOB_ALREADY_STARTED: 'err.jobStarted',
  STOCK_NEGATIVE: 'err.stockNegative',
  CODE_TAKEN: 'err.codeTaken',
  IN_USE: 'err.inUse',
  JOB_NOT_FOUND: 'err.jobNotFound',
  JOB_STATE_CONFLICT: 'err.jobState',
  RUN_OPEN: 'td.flow.error.RUN_OPEN',
  RUN_STILL_ACTIVE: 'err.runStillActive',
  PAPER_POSITION_RETIRED: 'err.paperPositionGone',
  PAPER_POSITION_NOT_FOUND: 'err.paperPositionGone',
  PICKUP_NOT_OVERDUE: 'err.pickupNotOverdue',
  PICKUP_FOLLOWUP_UNSUPPORTED: 'err.pickupFollowupGone',
  PASSWORD_INCORRECT: 'err.passwordIncorrect',
  TECHNICIAN_IN_APP: 'err.technicianInApp',
  LOGIN_NOT_LOCKED: 'err.loginNotLocked',
  ACCOUNT_NOT_ACTIVE: 'err.accountNotActive',
  PROFILE_NOT_EDITABLE: 'err.profileNotEditable',
  ADMIN_PROTECTED: 'err.adminProtected',
  SELF_CHANGE: 'err.selfChange',
  GATEWAY_DISABLED: 'err.gatewayPaused',
  MAINTENANCE: 'err.maintenance',
  INVALID_AUDIENCE: 'err.announce',
  ANNOUNCEMENT_EMPTY: 'err.announce',
  SWITCH_NOT_AVAILABLE: 'err.switchUnavailable',
  INVALID_SWITCH_VALUE: 'err.switchValue',
  SWITCH_NOT_FOUND: 'err.switchValue',
  FAITHFUL_NEEDS_REGIONS: 'err.faithfulNeedsRegions',
  PAPER_SIZE_MISMATCH: 'err.paperSizeMismatch',
  RUN_ALREADY_CLOSED: 'err.runAlreadyClosed',
  ORDER_NOT_DELIVERING: 'err.orderNotDelivering',
  SHIPMENT_NOT_FAILED: 'err.shipmentNotFailed',
  PICKUP_CONTACT_MISSING: 'err.pickupContactMissing',
  ORDER_CLOSE_UNSUPPORTED: 'err.orderCloseUnsupported',
  SHIPMENT_IN_TRANSIT: 'err.shipmentInTransit',
  REFUND_AMOUNT_INVALID: 'err.refundAmountInvalid',
  ACCOUNT_HAS_OPEN_WORK: 'err.accountHasOpenWork',
  STOCK_ALREADY_SETTLED: 'err.stockAlreadySettled',
  NOTHING_TO_SETTLE: 'err.nothingToSettle',
  WASTE_OUT_OF_RANGE: 'err.wasteOutOfRange',
  STOCK_SETTLE_NOT_ALLOWED: 'err.stockSettleNotAllowed',
  JOB_NOT_ACTIVE: 'err.jobState',
  ORDER_NOT_ACTIVE: 'err.orderNotActive',
  JOB_NOT_DOWNLOADED: 'err.jobNotDownloaded',
  CALIBRATION_REQUIRED: 'err.calRequired',
  SIMULATION_REQUIRED: 'err.simRequired',
  SIMULATION_FAILED: 'err.simFailed',
  JOB_HASH_MISMATCH: 'err.hashMismatch',
  CHECKLIST_INCOMPLETE: 'err.checklist',
  INVALID_PROBE_POINTS: 'err.probes',
  PROGRESS_REQUIRED: 'err.progress',
  PHOTO_REQUIREMENTS_NOT_MET: 'err.photoReqs',
  INVALID_PHOTO: 'err.photoInvalid',
  INVALID_PHOTO_KEY: 'err.photoInvalid',
  PHOTO_TOO_SMALL: 'err.photoSmall',
  TOO_MANY_PHOTOS: 'err.photoMany',
  QC_NOTE_REQUIRED: 'err.qcNote',
  PHOTO_REMOVED: 'err.photoRemoved',
  PHOTO_NOT_FOUND: 'err.photoGone',
  // Showcase of real orders on the home page (7o, 7o-2)
  SHOWCASE_CONSENT_NOT_AVAILABLE: 'err.showcaseNotAvailable',
  SHOWCASE_CONSENT_REQUIRED: 'err.showcaseConsentRequired',
  PHOTO_NOT_SHOWABLE: 'err.photoNotShowable',
  PHOTO_FILE_GONE: 'err.photoFileGone',
  SHOWCASE_NOT_FOUND: 'err.showcaseNotFound',
  REWRITE_LIMIT_REACHED: 'err.rewriteLimit',
  ACCEPTANCE_CLOSED: 'err.acceptanceClosed',
  DOWNLOAD_FAILED: 'err.downloadFailed',
  FILE_MISSING: 'err.fileMissing',
  INVALID_ADDRESS: 'err.invalidAddress',
  ADDRESS_NAMES_REQUIRED: 'err.addressNames',
  SERVICE_NOT_AVAILABLE: 'err.serviceGone',
  INVALID_SLOT: 'err.invalidSlot',
  SLOT_TOO_FAR: 'err.slotFar',
  INVALID_CONTACT: 'err.invalidContact',
  FINAL_ALREADY_PAID: 'err.finalPaid',
  FINAL_PAYMENT_NOT_EXPECTED: 'err.finalNotExpected',
  DELIVERY_NOT_READY: 'err.deliveryNotReady',
  SHIPPING_FEE_UNAVAILABLE: 'err.shippingFee',
  FEE_CHANGED: 'err.feeChanged',
  SHIPMENT_NOT_EXPECTED: 'sp.error.SHIPMENT_NOT_EXPECTED',
  SHIPPING_SERVICE_NOT_CHOSEN: 'sp.error.SHIPPING_SERVICE_NOT_CHOSEN',
  SHIPMENT_ALREADY_EXISTS: 'sp.error.SHIPMENT_ALREADY_EXISTS',
  SHIPMENT_NOT_CANCELLABLE: 'sp.error.SHIPMENT_NOT_CANCELLABLE',
  CARRIER_REJECTED: 'sp.error.CARRIER_REJECTED',
  CARRIER_UNAVAILABLE: 'sp.error.CARRIER_UNAVAILABLE',
  CARRIER_NOT_CONFIGURED: 'sp.error.CARRIER_NOT_CONFIGURED',
  SHIPMENT_NOT_FOUND: 'sp.error.SHIPMENT_NOT_FOUND',
  NOT_A_MOCK_SHIPMENT: 'sp.error.NOT_A_MOCK_SHIPMENT',
  PICKUP_NOT_EXPECTED: 'sp.error.PICKUP_NOT_EXPECTED',
  PICKUP_PHONE_MISMATCH: 'sp.error.PICKUP_PHONE_MISMATCH',
  ORDER_NOT_DELIVERED: 'sp.error.ORDER_NOT_DELIVERED',
  RECEIPT_ALREADY_CONFIRMED: 'sp.error.RECEIPT_ALREADY_CONFIRMED',
  DELIVERY_NOT_CHOSEN: 'fp.chooseFirst',
}

/**
 * What to show for an error from the API: a translation key when the code has one in `ERROR_KEYS`, otherwise
 * `msg:<CODE>:<backend message>`. Show it with `errText`, which picks the words of the language in use.
 */
export function orderErrorKey(e: unknown): string {
  if (!(e instanceof ApiError)) return 'err.unknown'
  const known = ERROR_KEYS[e.code]
  if (known) return known
  if (e.status >= 500) return 'auth.err.server'
  return e.status >= 400 ? `msg:${e.code}:${e.message ?? ''}` : 'err.unknown'
}

/**
 * Text for a value from `orderErrorKey` (or any key). For a `msg:` value: in Vietnamese the backend's own sentence (it
 * is written in Vietnamese and carries the figures); in English and Japanese the code's `err.c.<CODE>` sentence, or the
 * general one, so a page never mixes in words of a language that was not chosen.
 */
export const errText = (t: (key: string) => string, key: string): string => {
  if (!key.startsWith('msg:')) return t(key)
  const rest = key.slice(4)
  const cut = rest.indexOf(':')
  const code = cut < 0 ? '' : rest.slice(0, cut)
  const said = cut < 0 ? rest : rest.slice(cut + 1)
  if (currentLang() === 'vi' && said) return said
  const own = `err.c.${code}`
  const worded = code ? t(own) : own
  return worded !== own ? worded : t('err.unknown')
}

/** Field problems of a 422 (`details: [{field}]`), one line per field in the language in use. */
export function errDetails(e: unknown, t: (key: string, vars?: Record<string, string | number>) => string): string[] {
  if (!(e instanceof ApiError) || !Array.isArray(e.details)) return []
  return (e.details as { field?: string }[])
    .map((d) => d.field ?? '')
    .filter(Boolean)
    .map((field) => {
      const name = field.split('.').pop() ?? field
      const label = t(`err.f.${name}`)
      return t('err.fieldBad', { field: label === `err.f.${name}` ? name : label })
    })
}

/** Which part of the form a problem from `ORDER_INCOMPLETE` points at (`details[].field`). */
export function incompleteFields(e: unknown): string[] {
  if (!(e instanceof ApiError) || !Array.isArray(e.details)) return []
  return (e.details as { field?: string }[]).map((d) => d.field ?? '').filter(Boolean)
}

// ---------- photo editing ----------

export interface CropBox {
  x: number
  y: number
  w: number
  h: number
}

/** Rotation (0, 90, 180, 270) and crop (fractions 0 to 1 of the rotated photo) of an uploaded original. The backend checks the photo again. */
export async function editPhoto(
  orderId: number,
  inputId: number,
  patch: { rotation_deg?: 0 | 90 | 180 | 270; crop_box?: CropBox | null },
): Promise<OrderInput> {
  return toInput(await api<RawInput>(`/orders/${orderId}/inputs/${inputId}`, { method: 'PATCH', body: patch }))
}

/** Rotation and crop as the backend stored them in `crop_box` / the input. */
export const cropOf = (i: OrderInput): CropBox | null => {
  const c = i.cropBox
  return c && ['x', 'y', 'w', 'h'].every((k) => typeof c[k] === 'number') ? (c as unknown as CropBox) : null
}
