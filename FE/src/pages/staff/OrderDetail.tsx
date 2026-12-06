import { ChatCircleDots } from '@phosphor-icons/react'
import { useState } from 'react'
import type { Job } from '../../services/async'
import OrderPreview from '../../components/ui/OrderPreview'
import { STATUS_COLOR } from '../../constants/orderStatus'
import { useAsync } from '../../hooks/useAsync'
import { useMaterials } from '../../hooks/useMaterials'
import { useLocale, useT } from '../../i18n'
import { Link } from '../../router/router'
import { orderErrorKey, errText, photoIssues } from '../../services/orders'
import {
  REJECT_REASONS, acceptOrder, assignStaff, getStaffDirectory, getWork, orderJobs, orderPayments, rejectOrder, requestInfo,
  type RejectReason,
} from '../../services/workshop'
import { openChat } from '../../store/chatDock'
import { useUser } from '../../store/store'
import { fmt } from '../../utils/format'
import ChangeRequests from './ChangeRequests'
import { isManagerRole } from './RequireStaff'
import FulfillmentPanel, { FULFILLMENT_STATES } from './FulfillmentPanel'
import OrderExits from './OrderExits'
import PickupFollowup from './PickupFollowup'
import PaidOrderDesk, { PAID_STATES } from './PaidOrderDesk'
import ProductPhotosPanel from './ProductPhotosPanel'
import QuotationPanel from './QuotationPanel'
import SketchPanel from './SketchPanel'

/** Order statuses in which a job may already have product photos. */
const PHOTO_STATES = ['CONFIRMED', 'AWAITING_ACCEPTANCE', 'AWAITING_FINAL_PAYMENT', 'READY_TO_DELIVER', 'DELIVERING', 'COMPLETED']
const AFTER_QUOTE = ['AWAITING_PRIVACY', 'QUOTED', 'AWAITING_DEPOSIT', 'CONFIRMED', 'AWAITING_ACCEPTANCE', 'AWAITING_FINAL_PAYMENT', 'READY_TO_DELIVER', 'DELIVERING', 'COMPLETED']

/** One order for the workshop: what the customer sent, intake decisions, sketch, quotation, payments, jobs and chat. */
export default function OrderDetail({ id, onChanged, returnTo = '/staff/review' }: { id: number; onChanged: () => void; returnTo?: string }) {
  const t = useT()
  const locale = useLocale()
  const user = useUser()
  const manager = isManagerRole(user?.apiRole)
  const q = useAsync(() => getWork(id), [id], 20000)
  const order = q.data
  const mats = useMaterials({ paperId: order?.paperId ?? null, penId: order?.penId ?? null, inkId: order?.inkId ?? null })
  const staff = useAsync(() => (manager ? getStaffDirectory() : Promise.resolve([])), [manager])
  const payments = useAsync(() => (order && AFTER_QUOTE.includes(order.status) ? orderPayments(id) : Promise.resolve([])), [id, order?.status])
  const jobs = useAsync(() => (order && ['CONFIRMED', 'AWAITING_ACCEPTANCE'].includes(order.status) ? orderJobs(id) : Promise.resolve([])), [id, order?.status])

  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [panel, setPanel] = useState<'' | 'info' | 'reject'>('')
  const [note, setNote] = useState('')
  const [reason, setReason] = useState<RejectReason>('OTHER')
  const [staffId, setStaffId] = useState<number | null>(null)
  const [accepted, setAccepted] = useState(false)
  const [claimedElsewhere, setClaimedElsewhere] = useState(false)
  const [showSketch, setShowSketch] = useState(false)

  const run = async (job: Job, intake = false) => {
    if (busy) return
    setBusy(true)
    setErr('')
    try {
      await job()
      if (intake) setAccepted(true)
      setPanel('')
      setNote('')
      await q.reload()
      onChanged()
      if (intake) requestAnimationFrame(() => document.querySelector('.staff-intake-success')?.scrollIntoView({ block: 'start' }))
    } catch (e) {
      const code = (e as { code?: string }).code
      if (intake && ['ALREADY_ASSIGNED', 'ORDER_NOT_FOUND', 'STATE_CONFLICT'].includes(code ?? '')) {
        setClaimedElsewhere(true)
        setErr('staff.queue.claimedElsewhere')
        await q.reload()
        onChanged()
      } else {
        setErr(orderErrorKey(e))
        if (code === 'STATE_CONFLICT') { await q.reload(); onChanged() }
      }
    } finally {
      setBusy(false)
    }
  }

  if (q.error && !order) return <p className="lg-error" role="alert">{errText(t, orderErrorKey(q.error))}</p>
  if (!order) return <p className="sd-sub" role="status">{t('co.loading')}</p>

  const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(locale, { day: 'numeric', month: 'short', year: 'numeric' }) : '–')
  const mine = order.assignedStaffId !== null && order.assignedStaffId === user?.id
  const assignee = staff.data?.find((s) => s.id === order.assignedStaffId)
  const unassigned = order.assignedStaffId === null
  // Intake decisions belong to the Staff (a Manager gets 403): the Manager only chooses who owns the order.
  const chosen = unassigned && manager ? (staffId ?? staff.data?.[0]?.id ?? null) : null
  // A Staff who decides on an unclaimed order claims it in the same step.
  const canDecide = order.status === 'SUBMITTED' && !manager && (mine || unassigned)
  // The intake panel below assigns an unclaimed new order; this block moves any other order to a different Staff.
  const canAssign = manager && !(unassigned && order.status === 'SUBMITTED') && ['SUBMITTED', 'NEED_INFO', 'ACCEPTED', ...AFTER_QUOTE.filter((status) => status !== 'COMPLETED')].includes(order.status)
  const inputs = order.inputs
  // Photos the quality check warns about, with why (photo numbers as the customer saw them: the order of upload).
  const warned = inputs.filter((i) => i.kind === 'ORIGINAL_IMAGE').map((i, n) => ({ n: n + 1, issues: photoIssues(i) })).filter((w) => w.issues.length > 0)
  const canvas = inputs.find((i) => i.kind === 'CANVAS')
  const text = inputs.find((i) => i.kind === 'TEXT_CONTENT')

  const rows: [string, string][] = [
    [t('ov.type'), t(`ot.${order.type}`)],
    [t('or.qty'), String(order.quantity)],
    [t('or.paper'), order.workshopSuggest && !mats.paper ? t('co.sum.suggest') : mats.paper?.name ?? '–'],
    [t('or.pen'), mats.pen?.name ?? '–'],
    [t('or.ink'), mats.ink?.name ?? '–'],
    [t('wk.chars'), order.charCount !== null ? String(order.charCount) : '–'],
    [t(order.total !== null ? 'or.total' : 'ov.estimate'), order.total !== null ? fmt(order.total) : order.estMax !== null ? (order.estMin === order.estMax ? fmt(order.estMax) : `${fmt(order.estMin ?? 0)} – ${fmt(order.estMax)}`) : '–'],
    [t('wk.submitted'), day(order.submittedAt)],
    [t('wk.assignee'), unassigned ? t('wk.unclaimed') : mine ? t('wk.mine') : assignee?.fullName ?? `#${order.assignedStaffId}`],
  ]

  return (
    <div className="wk-order">
      <header className="wk-order-head">
        <div>
          <h2>{order.code}</h2>
          <p className="sd-sub">{order.customerName}</p>
        </div>
        <span className="vh-chip" style={{ color: STATUS_COLOR[order.status] }}>{t(`os.${order.status}`)}</span>
      </header>

      {!manager && accepted && order.status === 'ACCEPTED' && <section className="wk-block staff-intake-success" role="status">
        <h3>{t('staff.queue.accepted')}</h3>
        <div className="wk-actions">
          <button className="vh-btn vh-btn--primary vh-btn--md" onClick={() => { setShowSketch(true); requestAnimationFrame(() => document.getElementById('staff-sketch')?.scrollIntoView({ block: 'start', behavior: 'smooth' })) }}>{t('staff.queue.makeSketch')}</button>
          <Link className="vh-btn vh-btn--ghost vh-btn--md" to={returnTo}>{t('staff.queue.back')}</Link>
        </div>
      </section>}

      {canAssign && <section className="wk-block">
        <label className="vh-label">{t('wk.reassign')}
          <select className="vh-select" value={order.assignedStaffId ?? ''} disabled={busy || staff.loading} onChange={(e) => { if (e.target.value) void run(() => assignStaff(id, Number(e.target.value))) }}>
            <option value="" disabled>{t('wk.pickStaff')}</option>
            {(staff.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.fullName} · {t('wk.openOrders', { n: s.openOrders })}</option>)}
          </select>
        </label>
        {staff.error != null && <p className="lg-error" role="alert">{errText(t, orderErrorKey(staff.error))}</p>}
      </section>}

      <PickupFollowup order={order} onChanged={async () => { await q.reload(); onChanged() }} />
      <OrderExits order={order} onChanged={async () => { await q.reload(); onChanged() }} />

      {PAID_STATES.includes(order.status) && <PaidOrderDesk order={order} onChanged={async () => { await q.reload(); onChanged() }} />}

      {FULFILLMENT_STATES.includes(order.status) && <FulfillmentPanel order={order} onChanged={async () => { await q.reload(); onChanged() }} />}

      {/* What the customer sent on the left; the facts, the decision and the chat in a column on the right
          (owner 2026-12-06: read the order, decide beside it). Everything about later stages stays full width below. */}
      <div className="wk-top">
      <section className="wk-block wk-content" aria-label={t('wk.content')}>
        <h3>{t('wk.content')}</h3>
        <OrderPreview order={order} inkColor={mats.ink?.hex} viewer="workshop" />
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

        <div className="wk-side">
      <section className="wk-block wk-specs" aria-label={t('or.details')}>
        <h3>{t('or.details')}</h3>
        <dl className="wk-rows">
          {rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
          {order.note && <div><dt>{t('co.sum.note')}</dt><dd>{order.note}</dd></div>}
          {order.infoRequestNote && <div><dt>{t('wk.infoAsked')}</dt><dd>{order.infoRequestNote}</dd></div>}
          {order.rejectReason && <div><dt>{t('or.rejectedTitle')}</dt><dd>{t(`rr.${order.rejectReason}`)}{order.rejectNote ? `: ${order.rejectNote}` : ''}</dd></div>}
        </dl>
      </section>

      {order.status === 'SUBMITTED' && (
        <section className="wk-block wk-intake" aria-label={t('wk.intake')}>
          <h3>{t('wk.intake')}</h3>
          {unassigned && !manager && <p className="sd-sub">{t('wk.decideClaims')}</p>}
          {manager && <p className="sd-sub">{t('wk.managerIntake')}</p>}
          {manager && unassigned && (
            <div className="wk-form">
              <label className="vh-label wk-grow">
                {t('wk.pickStaff')}
                <select className="vh-select" value={chosen ?? ''} disabled={busy} onChange={(e) => setStaffId(Number(e.target.value))}>
                  {(staff.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.fullName} · {t('wk.openOrders', { n: s.openOrders })}</option>)}
                </select>
              </label>
              <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || chosen === null} onClick={() => void run(() => assignStaff(id, chosen!))}>{t('wk.assign')}</button>
            </div>
          )}
          {canDecide && !claimedElsewhere && panel === '' && (
            <div className="wk-actions">
              <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy} onClick={() => void run(() => acceptOrder(id), true)}>{t('wk.accept')}</button>
              <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={() => setPanel('info')}>{t('wk.askInfo')}</button>
              <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={() => setPanel('reject')}>{t('wk.reject')}</button>
            </div>
          )}
          {canDecide && panel === 'info' && (
            <div className="vh-stack" style={{ gap: 10 }}>
              <label className="vh-label" htmlFor="wk-note">{t('wk.infoLabel')}</label>
              <textarea id="wk-note" className="vh-textarea" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
              <div className="wk-actions">
                <button className="vh-btn vh-btn--ghost vh-btn--md" onClick={() => setPanel('')}>{t('ov.back')}</button>
                <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || !note.trim()} onClick={() => void run(() => requestInfo(id, note.trim()))}>{t('wk.sendInfo')}</button>
              </div>
            </div>
          )}
          {canDecide && panel === 'reject' && (
            <div className="vh-stack" style={{ gap: 10 }}>
              <label className="vh-label">
                {t('wk.rejectReason')}
                <select className="vh-select" value={reason} onChange={(e) => setReason(e.target.value as RejectReason)}>
                  {REJECT_REASONS.map((r) => <option key={r} value={r}>{t(`rr.${r}`)}</option>)}
                </select>
              </label>
              <label className="vh-label">
                {t('wk.rejectNote')}
                <textarea className="vh-textarea" rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
              </label>
              <div className="wk-actions">
                <button className="vh-btn vh-btn--ghost vh-btn--md" onClick={() => setPanel('')}>{t('ov.back')}</button>
                <button className="vh-btn vh-btn--white vh-btn--md" disabled={busy} onClick={() => void run(() => rejectOrder(id, reason, note))}>{t('wk.rejectConfirm')}</button>
              </div>
            </div>
          )}

        </section>
      )}

      {order.status !== 'DRAFT' && (
        <button type="button" className="vh-btn vh-btn--ghost vh-btn--md wk-link" onClick={() => openChat(order.id, false)}>
          <ChatCircleDots size={18} aria-hidden />
          {t('cd.ws.ask')}
        </button>
      )}
        </div>
      </div>

      {order.status !== 'SUBMITTED' && order.status !== 'NEED_INFO' && <ChangeRequests order={order} />}

      {err && <p className="lg-error" role="alert">{errText(t, err)}</p>}
      {claimedElsewhere && <Link to={returnTo} className="vh-btn vh-btn--ghost vh-btn--md">{t('staff.queue.back')}</Link>}

      {order.status === 'NEED_INFO' && <p className="sd-sub">{t('wk.waitingInfo')}</p>}

      {order.status === 'ACCEPTED' && (!accepted || showSketch) && (
        <div id="staff-sketch">
          <SketchPanel order={order} onChanged={() => { void q.reload(); onChanged() }} />
          <QuotationPanel order={order} onChanged={() => { void q.reload(); onChanged() }} />
        </div>
      )}

      {AFTER_QUOTE.includes(order.status) && <QuotationPanel order={order} readOnly onChanged={() => { void q.reload(); onChanged() }} />}

      {!!payments.data?.length && (
        <section className="wk-block" aria-label={t('dp.history')}>
          <h3>{t('dp.history')}</h3>
          <dl className="wk-rows">
            {payments.data.map((p) => (
              <div key={p.id}>
                <dt>
                  {p.gateway} · {t(`pst.${p.status}`)}
                  {p.mode === 'MOCK' ? ` · ${t('dp.mockTag')}` : p.mode === 'SANDBOX' ? ` · ${t('dp.sandboxTag')}` : ''}
                  {p.refundState ? ` · ${t(`pay.refund.${p.refundState}`)}` : ''}
                </dt>
                <dd>{fmt(p.amount)}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {!!jobs.data?.length && (
        <section className="wk-block" aria-label={t('wk.jobs')}>
          <h3>{t('wk.jobs')}</h3>
          <dl className="wk-rows">
            {jobs.data.map((j) => (
              <div key={j.id}>
                <dt>{j.robotCode} · {j.technicianName} · {t(`js.${j.status}`)}</dt>
                <dd>{new Date(j.slotStart).toLocaleString(locale, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      {PHOTO_STATES.includes(order.status) && <ProductPhotosPanel order={order} />}

      {manager && order.production === 'PENDING_SCHEDULE' && (
        <Link to={`/staff/schedule/${order.id}`} className="vh-btn vh-btn--primary vh-btn--md wk-link">{t('wk.goSchedule')}</Link>
      )}

    </div>
  )
}
