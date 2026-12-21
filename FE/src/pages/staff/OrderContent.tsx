import OrderPreview from '../../components/ui/OrderPreview'
import { useT } from '../../i18n'
import { photoIssues } from '../../services/orders'
import type { Paper } from '../../services/orders'
import type { getWork } from '../../services/workshop'

type WorkOrder = Awaited<ReturnType<typeof getWork>>

/** What the customer sent: the preview in the order's ink, the typed words, the photo-quality and system warnings and the
 *  stroke count of a drawing. One block for the order detail (`OrderDetail.tsx`) and the schedule (`ScheduleOrderBrief.tsx`),
 *  so both always show the same thing. */
export default function OrderContent({ order, inkColor, paper, penMm }: { order: WorkOrder; inkColor?: string | null; paper?: Paper | null; penMm?: number | null }) {
  const t = useT()
  const inputs = order.inputs
  // Photos the quality check warns about, with why (photo numbers as the customer saw them: the order of upload).
  const warned = inputs.filter((i) => i.kind === 'ORIGINAL_IMAGE').map((i, n) => ({ n: n + 1, issues: photoIssues(i) })).filter((w) => w.issues.length > 0)
  const canvas = inputs.find((i) => i.kind === 'CANVAS')
  const text = inputs.find((i) => i.kind === 'TEXT_CONTENT')

  return (
    <section className="wk-block wk-content" aria-label={t('wk.content')}>
      <h3>{t('wk.content')}</h3>
      <OrderPreview order={order} inkColor={inkColor ?? undefined} paperTone={paper?.toneHex} paperFace={paper?.faceUrl} penMm={penMm} viewer="workshop" />
      {text?.text && <p className="wk-text">{text.text}</p>}
      {warned.length > 0 && (
        <div className="wk-warn" role="status">
          <span>{t('wk.qualityWarn')}</span>
          {warned.map((w) => <span key={w.n} style={{ display: 'block' }}>{t('wk.qualityPhoto', { n: w.n, why: w.issues.map((code) => t(`co.quality.short.${code}`)).join(', ') })}</span>)}
        </div>
      )}
      {!!order.warnings.length && order.warnings.map((w) => <p key={w} className="wk-warn">{w}</p>)}
      {canvas?.canvas && <p className="sd-sub">{t('co.strokes', { n: canvas.canvas.strokes.length })}</p>}
    </section>
  )
}
