/** Pages and strokes of a hand-edited sketch, in the `vhrs-trajectory/1` units (millimetres). */
/** 'A6' | 'A5' | 'A4', or (backend 0040) a sheet of any size named 'WxH' in millimetres, e.g. '112x165'. */
export type PaperSize = string
/** `id` is the stroke's id in the version's document; strokes drawn in the editor have none. */
export interface EditorStroke { kind: string; points: [number, number][]; id?: string }
export interface EditorPage { size: PaperSize; strokes: EditorStroke[] }

/** Paper in millimetres, the unit of `vhrs-trajectory/1` (origin top-left, y down). */
export const PAPER_MM: Record<string, [number, number]> = { A6: [105, 148], A5: [148, 210], A4: [210, 297] }
export const SIZES: PaperSize[] = ['A6', 'A5', 'A4']
const SHEET_KEY = /^(\d{2,3}(?:\.5)?)x(\d{2,3}(?:\.5)?)$/
/** Width and height (mm) of a page's sheet, or null for a size the editor does not know. */
export function paperMm(size: PaperSize | undefined | null): [number, number] | null {
  if (!size) return null
  if (size in PAPER_MM) return PAPER_MM[size]
  const m = SHEET_KEY.exec(size)
  return m ? [Number(m[1]), Number(m[2])] : null
}
export const MAX_PAGES = 10
/** A point closer than this to the last one adds nothing to the pen path. */
export const MIN_STEP_MM = 0.4
export const PEN_MM = 0.7
export const HIT_MM = 3

export const blankPage = (size: PaperSize = 'A4'): EditorPage => ({ size, strokes: [] })

/** Reads a stored trajectory into editable pages; anything that is not a valid page or stroke is skipped. */
export function pagesFromTrajectory(data: unknown): EditorPage[] {
  const raw = (data as { pages?: unknown })?.pages
  if (!Array.isArray(raw)) return []
  const out: EditorPage[] = []
  for (const rp of raw as { paper?: { size?: string }; strokes?: unknown }[]) {
    const size = rp?.paper?.size as PaperSize | undefined
    if (!size || !paperMm(size)) continue
    const strokes: EditorStroke[] = []
    if (Array.isArray(rp.strokes)) {
      for (const rs of rp.strokes as { kind?: string; points?: unknown }[]) {
        if (!Array.isArray(rs?.points)) continue
        const points = (rs.points as unknown[]).flatMap((p) => (Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]) ? [[Number(p[0]), Number(p[1])] as [number, number]] : []))
        if (points.length >= 2) strokes.push({ kind: rs.kind ?? 'manual', points })
      }
    }
    out.push({ size, strokes })
  }
  return out
}

/**
 * Reads a version's `vhrs-sketch/2` document into editable pages, keeping each stroke's id so that removing strokes can
 * be saved as an edit of that version. Returns null when the document is missing or not readable as a whole.
 */
export function pagesFromDocument(doc: unknown): EditorPage[] | null {
  const raw = (doc as { pages?: unknown })?.pages
  if (!Array.isArray(raw) || !raw.length) return null
  const out: EditorPage[] = []
  for (const rp of raw as { paper_size?: string; strokes?: unknown }[]) {
    const size = rp?.paper_size as PaperSize | undefined
    if (!size || !paperMm(size) || !Array.isArray(rp.strokes)) return null
    const strokes: EditorStroke[] = []
    for (const rs of rp.strokes as { id?: unknown; kind?: string; points?: unknown }[]) {
      if (typeof rs?.id !== 'string' || !Array.isArray(rs.points)) return null
      const points = (rs.points as unknown[]).flatMap((p) => (Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]) ? [[Number(p[0]), Number(p[1])] as [number, number]] : []))
      strokes.push({ id: rs.id, kind: rs.kind ?? 'manual', points })
    }
    out.push({ size, strokes })
  }
  return out
}

/**
 * When the editor only removed strokes of the version it opened (same pages and sizes, nothing drawn), the ids removed
 * on each page, in page order (pages with nothing removed are left out). Null for any other change: that one is saved
 * as an upload. An empty list means nothing changed.
 */
export function removedOnly(initial: EditorPage[], pages: EditorPage[]): { page: number; ids: string[] }[] | null {
  if (initial.length !== pages.length) return null
  const out: { page: number; ids: string[] }[] = []
  for (let i = 0; i < pages.length; i++) {
    const before = initial[i], after = pages[i]
    if (before.size !== after.size) return null
    const kept = new Set<string>()
    for (const s of after.strokes) {
      if (!s.id || kept.has(s.id)) return null
      kept.add(s.id)
    }
    const known = new Set(before.strokes.map((s) => s.id))
    if ([...kept].some((id) => !known.has(id))) return null
    const ids = before.strokes.flatMap((s) => (s.id && !kept.has(s.id) ? [s.id] : []))
    if (ids.length) out.push({ page: i + 1, ids })
  }
  return out
}

/** The body for `POST /sketches`. Empty pages are dropped because the backend refuses a page without strokes. */
export function trajectoryFromPages(pages: EditorPage[]) {
  return {
    format: 'vhrs-trajectory/1',
    pages: pages.filter((p) => p.strokes.length).map((p) => ({
      paper: { size: p.size },
      strokes: p.strokes.map((s) => ({ kind: s.kind, points: s.points.map(([x, y]) => [Math.round(x * 100) / 100, Math.round(y * 100) / 100]) })),
    })),
  }
}
