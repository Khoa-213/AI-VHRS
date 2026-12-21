import { useEffect, useRef, useState } from 'react'
import { ApiError } from '../services/api'
import { fetchStyledPreview, templatePreviewUrl, type Alignment, type PreviewMaterials, type SheetSize, type TextLayout } from '../services/orders'

/**
 * Preview image of the customer's words in a template: one page as the robot would write it, with the chosen
 * alignment, letter height, placement on the sheet (`layoutJson`: the layout as JSON, so an equal layout does not ask
 * again) and sheet size. With a paper, pen or ink chosen the backend draws it on that paper, in that pen and ink, as the
 * order's sketch. Falls back to the picture without materials (a material that was withdrawn), then to the plain preview,
 * so the picture never disappears.
 *
 * Words or a layout the backend cannot write (a letter height too large for the sheet, a letter the template lacks, a bad
 * layout) are not hidden behind the plain preview (2026-12-08: a 90 mm part on A5 showed the default size, as if the
 * height did nothing): `problem` carries the error and the last picture that could be drawn stays.
 *
 * Words that do not fit on one sheet flow onto the next (2026-12-10: only the first sheet was shown, so the customer never
 * saw the rest of a long text): `pages` is how many sheets the words take, `page` the one drawn and `setPage` turns to
 * another. The page stays while the customer types; when the words get shorter it falls back to the last sheet left.
 */
const LAYOUT_ERRORS = new Set(['FONT_TOO_LARGE', 'UNSUPPORTED_CHARS', 'INVALID_LAYOUT'])
const layoutError = (e: unknown): e is ApiError => e instanceof ApiError && LAYOUT_ERRORS.has(e.code)

export function useStyledPreview(
  templateId: number | null, text: string, alignment: Alignment | null, fontSizeMm: number | null,
  layoutJson: string | null = null, paperSize: SheetSize = 'A5',
  paperId: number | null = null, penId: number | null = null, inkId: number | null = null,
) {
  const [src, setSrc] = useState<string | null>(null)
  const [problem, setProblem] = useState<ApiError | null>(null)
  const [page, setPage] = useState(1)
  const [pages, setPages] = useState(1)
  const shown = useRef<string | null>(null)                  // the object URL on screen, revoked when it is replaced
  const show = (next: string | null) => {
    if (shown.current && shown.current !== next) URL.revokeObjectURL(shown.current)
    shown.current = next?.startsWith('blob:') ? next : null
    setSrc(next)
  }

  useEffect(() => {
    if (templateId === null || !text.trim()) {
      show(null)
      setProblem(null)
      setPage(1)
      setPages(1)
      return
    }
    const ctl = new AbortController()
    const layout = layoutJson ? (JSON.parse(layoutJson) as TextLayout) : null
    const materials: PreviewMaterials | null = paperId || penId || inkId ? { paperId, penId, inkId } : null
    const draw = (m: PreviewMaterials | null) => fetchStyledPreview(templateId, text, alignment, fontSizeMm, ctl.signal, layout, paperSize, m, page)
    draw(materials)
      .catch((e: unknown) => {
        if (!materials || ctl.signal.aborted || layoutError(e)) throw e
        return draw(null)
      })
      .then((drawn) => {
        if (ctl.signal.aborted) return
        show(URL.createObjectURL(drawn.blob))
        setProblem(null)
        setPages(drawn.pages)
        // Past the last sheet the backend draws the last one: say so, which asks for nothing new once the pages agree.
        if (page > drawn.pages) setPage(drawn.pages)
      })
      .catch((e: unknown) => {
        if (ctl.signal.aborted) return
        if (layoutError(e)) { setProblem(e); return }          // keeps the last picture that could be drawn
        setProblem(null)
        setPage(1)                                             // the plain picture is the first sheet only
        setPages(1)
        show(templatePreviewUrl(templateId, text))
      })
    return () => { ctl.abort() }
  }, [templateId, text, alignment, fontSizeMm, layoutJson, paperSize, paperId, penId, inkId, page])

  useEffect(() => () => { if (shown.current) URL.revokeObjectURL(shown.current) }, [])

  return { src, problem, page: Math.min(page, pages), pages, setPage }
}
