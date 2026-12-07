import { PAPER_SIZE_MM, PAPER_SIZES, SHEET_MIN_MM, SHEET_SLACK_MM, type AdminPaper, type Orientation, type SheetBody, type WritingBody } from '../../services/manage'

/**
 * The sheet of a paper type as the Manager enters it (BE 7z-16, migration 0041): the class first, then how the sheet lies
 * (portrait / landscape), then its measured size that way round, then the printed margins and ruling. The figures are
 * checked here as the backend checks them, and a small drawing shows the sheet with its margins and lines.
 */
export interface SheetDraft {
  size: string
  orientation: Orientation
  w: string
  h: string
  mTop: string
  mBottom: string
  mLeft: string
  mRight: string
  ruled: boolean
  firstLine: string
  pitch: string
}

const s = (v: number | null) => (v === null ? '' : String(v))

export const emptySheet = (): SheetDraft => ({
  size: 'A5', orientation: 'PORTRAIT', w: '', h: '', mTop: '', mBottom: '', mLeft: '', mRight: '', ruled: false, firstLine: '', pitch: '',
})

export const sheetFromPaper = (p: AdminPaper): SheetDraft => ({
  size: p.size, orientation: p.orientation, w: s(p.sheetW), h: s(p.sheetH),
  mTop: s(p.writing.marginTop), mBottom: s(p.writing.marginBottom), mLeft: s(p.writing.marginLeft), mRight: s(p.writing.marginRight),
  ruled: p.writing.firstLine !== null && p.writing.linePitch !== null, firstLine: s(p.writing.firstLine), pitch: s(p.writing.linePitch),
})

/** The class's nominal size the way the sheet lies: [width, height]. */
export const nominal = (size: string, o: Orientation): [number, number] => {
  const [a, b] = PAPER_SIZE_MM[size] ?? [148, 210]
  return o === 'LANDSCAPE' ? [b, a] : [a, b]
}

export const n = (v: string) => (v.trim() === '' ? null : Number(v))

/** The smallest class that holds a measured sheet lying as it is (each side at most SHEET_SLACK_MM over the class), with the
    orientation its sides give; null when no class holds it (longer than an A4 plus the slack). Owner 2026-12-06: the Manager
    types the measured size of any sheet and the class follows, instead of choosing a class first. The class only files the
    paper (price, stock, parcel); the robot writes the measured sheet. */
export function classFor(w: number, h: number): { size: string; orientation: Orientation } | null {
  const orientation: Orientation = w > h ? 'LANDSCAPE' : 'PORTRAIT'
  let best: { size: string; area: number } | null = null
  for (const size of PAPER_SIZES) {
    const [nw, nh] = nominal(size, orientation)
    if (w <= nw + SHEET_SLACK_MM && h <= nh + SHEET_SLACK_MM && (!best || nw * nh < best.area)) best = { size, area: nw * nh }
  }
  return best && { size: best.size, orientation }
}

/** The draft with a new measurement: once both sides are typed, the class and orientation follow them. */
export function withMeasure(d: SheetDraft, patch: Partial<Pick<SheetDraft, 'w' | 'h'>>): SheetDraft {
  const next = { ...d, ...patch }
  const w = n(next.w), h = n(next.h)
  if (w === null || h === null || !(w > 0 && h > 0)) return next
  return { ...next, ...(classFor(w, h) ?? { orientation: w > h ? 'LANDSCAPE' : 'PORTRAIT' }) }
}

/** What the backend would refuse, as a translation key; null when the draft can be sent. */
export function sheetProblem(d: SheetDraft, measureRequired: boolean): string | null {
  const w = n(d.w), h = n(d.h)
  if ((w === null) !== (h === null) || (measureRequired && w === null)) return 'mg.sh.err.measure'
  const [nw, nh] = nominal(d.size, d.orientation)
  const W = w ?? nw, H = h ?? nh
  if (w !== null && h !== null) {
    if (!(w > 0 && h > 0)) return 'mg.sh.err.measure'
    if (Math.min(w, h) < SHEET_MIN_MM) return 'mg.sh.err.small'
    if (!classFor(w, h)) return 'mg.sh.err.tooBig'
    if ((d.orientation === 'PORTRAIT' && w > h) || (d.orientation === 'LANDSCAPE' && w < h)) return 'mg.sh.err.orient'
    if (w > nw + SHEET_SLACK_MM || h > nh + SHEET_SLACK_MM) return 'mg.sh.err.class'
  }
  const [t, b, l, r] = [d.mTop, d.mBottom, d.mLeft, d.mRight].map((x) => n(x) ?? 0)
  if (W - l - r < 10 || H - t - b < 10) return 'mg.sh.err.margins'
  if (d.ruled) {
    const f = n(d.firstLine), p = n(d.pitch)
    if (f === null || p === null || p < 3 || p > 40 || f <= 0 || f >= H) return 'mg.sh.err.ruling'
  }
  return null
}

/** The body for `POST` / `PATCH /manager/papers`: only what was typed. */
export function sheetBody(d: SheetDraft): SheetBody {
  const w = n(d.w), h = n(d.h)
  const writing: WritingBody = {}
  const put = (k: keyof WritingBody, v: string) => { const x = n(v); if (x !== null) writing[k] = x }
  put('margin_top_mm', d.mTop); put('margin_bottom_mm', d.mBottom); put('margin_left_mm', d.mLeft); put('margin_right_mm', d.mRight)
  if (d.ruled) { put('first_line_mm', d.firstLine); put('line_pitch_mm', d.pitch) }
  return {
    size: d.size, orientation: d.orientation,
    ...(w !== null && h !== null ? { sheet_width_mm: w, sheet_height_mm: h } : {}),
    ...(Object.keys(writing).length ? { writing } : {}),
  }
}

