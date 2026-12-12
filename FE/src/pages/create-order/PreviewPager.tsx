import { useT } from '../../i18n'

/**
 * Page buttons for the preview of typed words (2026-12-10): a long text flows onto a second sheet, and the picture is one
 * sheet at a time. Nothing is shown while the words fit on one sheet. Looks like the pager of the order's sketch
 * (`SketchView`), so both previews turn pages the same way.
 */
export default function PreviewPager({ page, pages, onPage, className = '' }: {
  page: number
  pages: number
  onPage: (page: number) => void
  className?: string
}) {
  const t = useT()
  if (pages <= 1) return null
  const at = Math.min(Math.max(page, 1), pages)
  return (
    <div className={`oa-pager co-preview-pager${className ? ` ${className}` : ''}`}>
      <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={at <= 1} aria-label={t('oa.prevPage')} onClick={() => onPage(at - 1)}>‹</button>
      <span className="vh-mono" aria-live="polite">{t('oa.page', { n: at, total: pages })}</span>
      <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={at >= pages} aria-label={t('oa.nextPage')} onClick={() => onPage(at + 1)}>›</button>
    </div>
  )
}
