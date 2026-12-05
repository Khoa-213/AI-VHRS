import { api, apiFile, ApiError } from './api'

/**
 * The customer's own handwriting (OT-2, `BE/docs/FE_API_GUIDE.md` 7y): a "style" is built from the fixed sample sheet, one
 * character per box, either written on the printed sheet and photographed, or written on the screen with a pen
 * (iPad + Apple Pencil, any pointer) and sent as strokes. The Manager approves it; an approved style writes orders.
 */
export type StyleStatus = 'DRAFT' | 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED' | 'DELETED'
export type CellStatus = 'OK' | 'EMPTY' | 'OVERFLOW' | 'NOISY' | 'MARKS_UNCLEAR' | 'INCOMPLETE'

export interface StylePage { pageNo: number; uploadedAt: string; cells: Record<CellStatus, number> }
export interface Style {
  id: number
  name: string
  status: StyleStatus
  keepConsent: boolean
  coveragePct: number
  /** Characters and marks (`acute`, `breve`...) with no usable sample yet. */
  missing: string[]
  issues: { cell: string; char: string; status: CellStatus }[]
  reviewNote: string | null
  /** Boxes (`p1c07`) or marks (`p3c32:acute`) the Manager dropped. */
  rejectedSamples: string[]
  /** Boxes that look written for the character printed next to them (the writer slipped a box): a warning only. */
  suspects: { cell: string; pageNo: number; char: string; like: string; confirmed: boolean }[]
  submittedAt: string | null
  approvedAt: string | null
  createdAt: string
  pagesTotal: number
  pages: StylePage[]
}

interface RawStyle {
  id: number; name: string; status: StyleStatus; keep_consent: boolean; coverage_pct: number; missing: string[]
  issues: { cell: string; char: string; status: CellStatus }[]; review_note: string | null; rejected_samples?: string[]; suspects?: { cell: string; page_no: number; char: string; like: string; confirmed?: boolean }[]; submitted_at: string | null
  approved_at: string | null; created_at: string; pages_total: number
  pages: { page_no: number; uploaded_at: string; cells: Record<CellStatus, number> }[]
}

const toStyle = (r: RawStyle): Style => ({
  id: r.id, name: r.name, status: r.status, keepConsent: r.keep_consent, coveragePct: r.coverage_pct, missing: r.missing,
  issues: r.issues, reviewNote: r.review_note, rejectedSamples: r.rejected_samples ?? [], suspects: (r.suspects ?? []).map((x) => ({ cell: x.cell, pageNo: x.page_no, char: x.char, like: x.like, confirmed: !!x.confirmed })), submittedAt: r.submitted_at, approvedAt: r.approved_at, createdAt: r.created_at,
  pagesTotal: r.pages_total, pages: r.pages.map((p) => ({ pageNo: p.page_no, uploadedAt: p.uploaded_at, cells: p.cells })),
})

export const listStyles = async (): Promise<Style[]> => (await api<RawStyle[]>('/styles')).map(toStyle)
export const getStyle = async (id: number): Promise<Style> => toStyle(await api<RawStyle>(`/styles/${id}`))
export const createStyle = async (name: string, keepConsent: boolean): Promise<Style> =>
  toStyle(await api<RawStyle>('/styles', { method: 'POST', body: { name, right_to_use_confirmed: true, keep_consent: keepConsent } }))
export const submitStyle = async (id: number): Promise<Style> => toStyle(await api<RawStyle>(`/styles/${id}/submit`, { method: 'POST' }))
/** Write a style again: a turned-down one reopens as it is, an approved one gives a draft copy (`POST /styles/{id}/revise`). */
/** The customer says a box flagged as written for the letter next to it is written right (after writing it again twice). */
export const confirmSlip = async (id: number, cell: string): Promise<Style> =>
  toStyle(await api<RawStyle>(`/styles/${id}/cells/${cell}/confirm`, { method: 'POST' }))
export const reviseStyle = async (id: number): Promise<Style> => toStyle(await api<RawStyle>(`/styles/${id}/revise`, { method: 'POST' }))
export const deleteStyle = (id: number) => api(`/styles/${id}`, { method: 'DELETE' })

/** Approved styles only: what an order may be written with (`GET /catalog/my-styles`). */
export interface MyStyle { id: number; name: string; coveragePct: number | null }
export const getMyStyles = async (): Promise<MyStyle[]> =>
  (await api<{ id: number; name: string; coverage_pct: number | string | null }[]>('/catalog/my-styles'))
    .map((s) => ({ id: s.id, name: s.name, coveragePct: s.coverage_pct === null ? null : Number(s.coverage_pct) }))

// ---- the sheet on the screen -------------------------------------------------------------------------------------------
export interface SheetCell { id: string; page: number; index: number; char: string; row: number; col: number }
export interface SheetLayout { pages: number; boxMm: number; baselineMm: number; xHeightMm: number; cols: number; cells: SheetCell[] }

export async function getSheetLayout(): Promise<SheetLayout> {
  const r = await api<{ pages: number; box_mm: number; baseline_mm: number; x_height_mm: number; cols: number; cells: SheetCell[] }>('/styles/sheet-layout')
  return { pages: r.pages, boxMm: r.box_mm, baselineMm: r.baseline_mm, xHeightMm: r.x_height_mm, cols: r.cols, cells: r.cells }
}

/** A stroke as the pen drew it: points in millimetres from the box's top-left corner. */
export type Stroke = [number, number][]
/** `traced`: a box read from the photo of the page and sent along unchanged (not written on the screen). */
export interface DrawnCell { cell: string; strokes: Stroke[]; traced?: boolean }
export interface PageResult { pageNo: number; cells: { cell: string; char: string; status: CellStatus }[] }

export async function putDrawnPage(id: number, pageNo: number, cells: DrawnCell[], penWidthMm = 0.5): Promise<PageResult> {
  const r = await api<{ page_no: number; cells: PageResult['cells'] }>(`/styles/${id}/pages/${pageNo}/drawn`, {
    method: 'PUT', body: { cells, pen_width_mm: penWidthMm },
  })
  return { pageNo: r.page_no, cells: r.cells }
}

export async function getDrawnPage(id: number, pageNo: number): Promise<{ penWidthMm: number; cells: DrawnCell[] } | null> {
  const r = await api<{ page_no: number; pen_width_mm: number; cells: DrawnCell[] } | null>(`/styles/${id}/pages/${pageNo}/drawn`)
  return r ? { penWidthMm: r.pen_width_mm, cells: r.cells } : null
}

/** Every box of the pages done so far as the server read it (a photo or the screen); strokes in x-height units from the
 * box's printed baseline, y down (`GET /styles/{id}/cells`). */
export interface ReadCell { cell: string; pageNo: number; char: string; status: CellStatus; strokes: Stroke[]; rejected: boolean }
export const getStyleCells = async (id: number): Promise<ReadCell[]> =>
  (await api<{ cell: string; page_no: number; char: string; status: CellStatus; strokes: Stroke[]; rejected: boolean }[]>(`/styles/${id}/cells`))
    .map((c) => ({ cell: c.cell, pageNo: c.page_no, char: c.char, status: c.status, strokes: c.strokes, rejected: c.rejected }))

/** x-height units from the baseline (as the server keeps a box) -> millimetres from the box's top-left (as it is drawn). */
export const toBoxMm = (strokes: Stroke[], lay: { baselineMm: number; xHeightMm: number }): Stroke[] =>
  strokes.map((s) => s.map(([x, y]) => [Math.round(x * lay.xHeightMm * 100) / 100, Math.round((y * lay.xHeightMm + lay.baselineMm) * 100) / 100] as [number, number]))

/** The printed sheet: ask for a signed link, PUT the photo there, then confirm (the backend reads the page). */
export async function uploadSheetPage(id: number, pageNo: number, file: File): Promise<PageResult> {
  const mime = file.type === 'image/png' ? 'image/png' : 'image/jpeg'
  const ticket = await api<{ upload_id: string; upload_url: string; method: string }>(`/styles/${id}/pages/${pageNo}/upload-url`, {
    method: 'POST', body: { mime_type: mime, size_bytes: file.size },
  })
  let res: Response
  try {
    res = await fetch(ticket.upload_url, { method: ticket.method || 'PUT', headers: { 'Content-Type': mime }, body: file })
  } catch (e) {
    throw new ApiError(0, 'NETWORK', e instanceof Error ? e.message : 'Network error')
  }
  if (!res.ok) throw new ApiError(res.status, 'UPLOAD_FAILED', `Upload failed (${res.status})`)
  const r = await api<{ page_no: number; cells: PageResult['cells'] }>(`/styles/${id}/pages/${pageNo}/confirm`, {
    method: 'POST', body: { upload_id: ticket.upload_id, mime_type: mime },
  })
  return { pageNo: r.page_no, cells: r.cells }
}

/** The sheet PDF, through the signed-in fetch (the link needs the token), as an object URL to open or save. */
export async function sheetPdfUrl(): Promise<string> {
  const { blob } = await apiFile('/styles/sheet.pdf')
  return URL.createObjectURL(blob)
}

/** A sentence written with the style as it stands (`POST /styles/{id}/preview`); empty text = the backend's own sentence. */
export const previewStyle = async (id: number, text: string) => {
  const r = await api<{ text: string; missing: string[]; width_mm: number; height_mm: number; strokes: [number, number][][] }>(
    `/styles/${id}/preview`, { method: 'POST', body: { text: text.trim() || null } })
  return { text: r.text, missing: r.missing, widthMm: r.width_mm, heightMm: r.height_mm, strokes: r.strokes }
}
