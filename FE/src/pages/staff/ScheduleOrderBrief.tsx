import { X } from '@phosphor-icons/react'
import { useEffect, useRef, type ReactNode } from 'react'
import { useAsync } from '../../hooks/useAsync'
import { useMaterials } from '../../hooks/useMaterials'
import { useT, useTn } from '../../i18n'
import { Link } from '../../router/router'
import { errText, orderErrorKey } from '../../services/orders'
import { getWork } from '../../services/workshop'
import OrderContent from './OrderContent'

/** The name, then the facts it does not already say: catalog names often carry them ("Giấy mỹ thuật 120 gsm A4"). */
function withFacts(name: string, facts: string[]) {
  const squash = (x: string) => x.toLowerCase().replace(/\s+/g, '')
  return [name, ...facts.filter((f) => !squash(name).includes(squash(f)))].join(' · ')
}

/** The order being booked, opened over the schedule with "View details" (owner 2026-12-08: a popup to read, not a block
 *  that pushes the calendar down): what the customer sent and the paper, pen and ink it uses, read only, with a link to the
 *  full order. What the customer sent is `OrderContent`, the block of `OrderDetail.tsx`. */
export default function ScheduleOrderBrief({ id, code, onClose }: { id: number; code: string; onClose: () => void }) {
  const t = useT()
  const tn = useTn()
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  const frame = (body: ReactNode) => (
    <dialog ref={ref} className="sd-brief" aria-labelledby="sd-brief-title" onClose={onClose}
      onClick={(e) => { if (e.target === e.currentTarget) ref.current?.close() }}>
      <header className="sd-brief-head">
        <h2 id="sd-brief-title">{t('wk.sched.detailTitle', { code })}</h2>
        <button type="button" className="sd-brief-x" aria-label={t('mg.sv.close')} onClick={() => ref.current?.close()}><X size={18} aria-hidden /></button>
      </header>
      {body}
    </dialog>
  )
  const q = useAsync(() => getWork(id), [id])
  const order = q.data
  const mats = useMaterials({ paperId: order?.paperId ?? null, penId: order?.penId ?? null, inkId: order?.inkId ?? null })

  if (q.error && !order) return frame(<p className="lg-error" role="alert">{errText(t, orderErrorKey(q.error))}</p>)
  if (!order) return frame(<p className="sd-sub" role="status">{t('co.loading')}</p>)

  const { paper, pen, ink } = mats
  const rows: [string, React.ReactNode][] = [
    [t('ov.type'), t(`ot.${order.type}`)],
    [t('or.qty'), String(order.quantity)],
    [t('or.paper'), paper ? withFacts(tn(paper.name), [paper.size, `${paper.gsm} gsm`]) : order.workshopSuggest ? t('co.sum.suggest') : '–'],
    [t('or.pen'), pen ? withFacts(tn(pen.name), [`${pen.strokeWidthMm} mm`]) : '–'],
    [t('or.ink'), ink ? (
      <>
        {ink.hex && <span aria-hidden style={{ display: 'inline-block', width: 10, height: 10, borderRadius: '50%', background: ink.hex, marginRight: 6, verticalAlign: 'middle' }} />}
        {tn(ink.name)}
      </>
    ) : '–'],
    [t('wk.chars'), order.charCount !== null ? String(order.charCount) : '–'],
  ]

  return frame(
    <div className="wk-top">
      <OrderContent order={order} inkColor={ink?.hex} paper={paper} penMm={pen?.strokeWidthMm} />
      <div className="wk-side">
        <section className="wk-block wk-specs" aria-label={t('or.details')}>
          <h3>{t('or.details')}</h3>
          <dl className="wk-rows">
            {rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
            {order.note && <div><dt>{t('co.sum.note')}</dt><dd>{order.note}</dd></div>}
          </dl>
        </section>
        <Link to={`/staff/review/${id}`} className="vh-btn vh-btn--ghost vh-btn--md wk-link">{t('wk.openOrder')}</Link>
      </div>
    </div>,
  )
}
