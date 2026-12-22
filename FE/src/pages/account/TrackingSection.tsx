import { useEffect, useState } from 'react'
import { STATUS_GROUP, orderLink, statusesOf } from '../../constants/orderStatus'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import { Link, useSearch } from '../../router/router'
import { addressLine, customerShipments, webLink, type Shipment } from '../../services/fulfillment'
import { errText, listOrders, orderErrorKey, type Order, type OrderStatus } from '../../services/orders'
import { getTracking, type TrackingEvent } from '../../services/tracking'
import { openChat } from '../../store/chatDock'
import { fmt } from '../../utils/format'
import { WORKSHOP_TZ } from '../../utils/pickupSlots'
import './tracking.css'
import { useReasonText } from '../../hooks/useReasonText'

/** Orders that have not reached the customer yet: the next move is theirs or the workshop's. */
export const TRACKED: OrderStatus[] = [...statusesOf('action'), ...statusesOf('workshop')]

/** The five steps of the tracking bar (`tk.step.0` to `tk.step.4`) and the step each status belongs to. */
const STEPS = [0, 1, 2, 3, 4]
const TRACK_STEP: Partial<Record<string, number>> = {
  SUBMITTED: 0, NEED_INFO: 0,
  ACCEPTED: 1, AWAITING_PRIVACY: 1, QUOTED: 1, AWAITING_DEPOSIT: 1,
  CONFIRMED: 2,
  AWAITING_ACCEPTANCE: 3, AWAITING_FINAL_PAYMENT: 3,
  READY_TO_DELIVER: 4, DELIVERING: 4, COMPLETED: 4,
}
const TROUBLE = ['FAILED', 'RETURNED']
/** A card was tapped: on a narrow screen the detail (under the list) is brought into view once it is drawn. */
let jump = false

/**
 * Account > Order tracking (owner 2026-12-08, design approved the same day): the orders not yet in the customer's hands on
 * the left, the chosen one (`?o=<id>`) on the right with its steps, what comes next, the journey (the order's moves and
 * the carrier's reports, `GET /orders/{id}/tracking`), the waybill or the pick-up slot, and what is in the order.
 */
export default function TrackingSection() {
  const t = useT()
  const search = useSearch()
  const list = useAsync(() => listOrders({ status: TRACKED, pageSize: 100 }), [], 60000)
  const orders = list.data?.items ?? []
  const asked = Number(new URLSearchParams(search).get('o'))
  const chosen = orders.find((o) => o.id === asked) ?? orders[0] ?? null

  return (
    <>
      <div className="ac-h2-row">
        <h2 className="ac-h2">{t('tk.title')}</h2>
        {orders.length > 0 && <span className="vh-mono ac-count">{t('tk.count', { n: list.data?.total ?? orders.length })}</span>}
      </div>
      {list.loading && !list.data && <p className="vh-lede" role="status">{t('co.loading')}</p>}
      {!!list.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(list.error))}</p>}
      {list.data && !orders.length && (
        <div className="ac-empty">
          <b>{t('tk.emptyTitle')}</b>
          <span>{t('tk.emptyBody')}</span>
          <Link to="/account/orders" className="vh-link">{t('tk.toHistory')}</Link>
        </div>
      )}
      {chosen && (
        <div className="tk">
          <section className="tk-list" aria-label={t('tk.listAria')}>
            <ul>
              {orders.map((o) => (
                <li key={o.id}>
                  <Link to={`/account/tracking?o=${o.id}`} className={`tk-card tk-card--${STATUS_GROUP[o.status as keyof typeof STATUS_GROUP]}${o.id === chosen.id ? ' on' : ''}`} aria-current={o.id === chosen.id ? 'true' : undefined} onClick={() => { jump = true }}>
                    <span className="tk-card-top"><span className="vh-mono">{o.code}</span><span>{t(`ot.${o.type}`)}</span></span>
                    <span className="tk-card-state"><i aria-hidden="true" />{t(`os.${o.status}`)}</span>
                    <Hint order={o} />
                  </Link>
                </li>
              ))}
            </ul>
            <p className="tk-note">{t('tk.listNote')} <Link to="/account/orders" className="vh-link">{t('tk.toHistory')}</Link></p>
          </section>
          <Detail key={chosen.id} order={chosen} />
        </div>
      )}
    </>
  )
}

const useStamp = () => {
  const locale = useLocale()
  return {
    day: (iso: string) => new Date(iso).toLocaleDateString(locale, { timeZone: WORKSHOP_TZ, day: '2-digit', month: '2-digit' }),
    long: (iso: string) => new Date(iso).toLocaleDateString(locale, { timeZone: WORKSHOP_TZ, weekday: 'long', day: '2-digit', month: '2-digit' }),
    time: (iso: string) => new Date(iso).toLocaleString(locale, { timeZone: WORKSHOP_TZ, day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }),
    clock: (iso: string) => new Date(iso).toLocaleTimeString(locale, { timeZone: WORKSHOP_TZ, hour: '2-digit', minute: '2-digit' }),
  }
}

/** One short line under a card: what the customer waits for. */
function Hint({ order: o }: { order: Order }) {
  const t = useT()
  const s = useStamp()
  let text = t('tk.hint.workshop')
  if (STATUS_GROUP[o.status as keyof typeof STATUS_GROUP] === 'action') text = t('tk.hint.action')
  else if (o.deliveryMethod === 'PICKUP' && o.pickupStart && o.status === 'READY_TO_DELIVER') text = t('tk.hint.pickup', { when: s.time(o.pickupStart) })
  else if (o.status === 'DELIVERING' && o.shippingEta) text = t('tk.hint.eta', { when: s.long(o.shippingEta) })
  return <span className="tk-card-hint">{text}</span>
}

function Detail({ order: o }: { order: Order }) {
  const t = useT()
  const s = useStamp()
  const open = o.status !== 'COMPLETED'
  const track = useAsync(() => getTracking(o.id), [o.id, o.status], open ? 30000 : undefined)
  const ships = useAsync(
    () => (o.deliveryMethod === 'DELIVERY' ? customerShipments(o.id) : Promise.resolve([] as Shipment[])),
    [o.id, o.deliveryMethod, o.status], open ? 30000 : undefined,
  )
  const events = track.data?.events ?? []
  useEffect(() => {
    if (!jump) return
    jump = false
    if (window.matchMedia('(max-width: 760px)').matches) document.getElementById('tk-detail-title')?.scrollIntoView({ block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }, [])
  const ship = ships.data?.[0] ?? null
  const trouble = !!ship && TROUBLE.includes(ship.status)
  const troubleReason = trouble ? events.find((e) => e.kind === 'SHIPMENT' && e.waybillCode === ship!.waybill_code && e.status === ship!.status)?.reason ?? null : null
  const action = STATUS_GROUP[o.status as keyof typeof STATUS_GROUP] === 'action'
  const step = TRACK_STEP[o.status] ?? 0

  // The day each step was reached: the oldest move of the order into one of its statuses.
  const reached: (string | null)[] = STEPS.map(() => null)
  for (const e of [...events].reverse()) {
    const i = e.kind === 'ORDER' ? TRACK_STEP[e.status] : undefined
    if (i !== undefined && i <= step && !reached[i]) reached[i] = e.at
  }

  const eta = ship?.eta ?? o.shippingEta
  let when = ''
  if (trouble) when = t('tk.when.trouble')
  else if (o.deliveryMethod === 'PICKUP' && o.pickupStart && ['READY_TO_DELIVER', 'AWAITING_FINAL_PAYMENT'].includes(o.status)) {
    when = o.pickupEnd ? t('tk.when.pickup', { day: s.long(o.pickupStart), from: s.clock(o.pickupStart), to: s.clock(o.pickupEnd) }) : t('tk.when.pickupAt', { when: s.time(o.pickupStart) })
  } else if (o.deliveryMethod === 'DELIVERY' && eta && ['READY_TO_DELIVER', 'DELIVERING'].includes(o.status)) when = t('tk.when.eta', { day: s.long(eta) })
  else if (o.eta) when = t('tk.when.ready', { day: s.long(o.eta) })

  return (
    <article className="tk-detail" aria-labelledby="tk-detail-title">
      <div className="tk-head">
        <div className="tk-head-text">
          <span className="vh-mono tk-sub">{o.code} · {t(`ot.${o.type}`)}</span>
          <h3 id="tk-detail-title" className={trouble ? 'bad' : ''}>{trouble ? t(`sp.status.${ship!.status}`) : t(`os.${o.status}`)}</h3>
          {when && <p>{when}</p>}
        </div>
        <div className="tk-actions">
          <button type="button" className="tk-btn" onClick={() => openChat(o.id)}>{t('tk.chat')}</button>
          <Link to={orderLink(o.id, o.status)} className="tk-btn tk-btn--solid">{t('tk.open')}</Link>
        </div>
      </div>

      <ol className="tk-steps" aria-label={t('tk.stepsAria', { n: step + 1, total: STEPS.length })}>
        {STEPS.map((i) => (
          <li key={i} className={i < step ? 'past' : i === step ? (trouble ? 'now bad' : 'now') : ''} aria-current={i === step ? 'step' : undefined}>
            <span className="tk-bar" aria-hidden="true" />
            <span className="tk-step-name">{t(`tk.step.${i}`)}</span>
            <span className="vh-mono tk-step-day">{reached[i] ? s.day(reached[i]!) : ''}</span>
          </li>
        ))}
      </ol>

      <div className={`tk-next${trouble ? ' tk-next--bad' : ''}`} role={trouble ? 'alert' : undefined}>
        <strong>{trouble ? t('tk.trouble.title') : t('tk.next.title')}</strong>
        <span>{trouble
          ? (troubleReason ? t(`tk.trouble.${ship!.status}Why`, { reason: troubleReason }) : t(`tk.trouble.${ship!.status}`))
          : t(`tk.next.${o.status}`)}</span>
        {(action || trouble) && (
          <div className="tk-next-act">
            {action && <Link to={orderLink(o.id, o.status)} className="tk-btn tk-btn--solid">{t('acct.row.act')}</Link>}
            {trouble && <button type="button" className="tk-btn tk-btn--solid" onClick={() => openChat(o.id)}>{t('tk.chat')}</button>}
          </div>
        )}
      </div>

      <div className="tk-cols">
        <section className="tk-journey" aria-labelledby="tk-journey-title">
          <h4 id="tk-journey-title">{t('tk.journey')}</h4>
          {track.loading && !track.data && <p role="status" className="tk-muted">{t('co.loading')}</p>}
          {!!track.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(track.error))}</p>}
          {track.data && !events.length && <p className="tk-muted">{t('tk.noEvents')}</p>}
          {!!events.length && (
            <ol>
              {events.map((e, i) => <Event key={`${e.kind}-${e.at}-${e.status}-${i}`} event={e} first={i === 0} when={s.time(e.at)} />)}
            </ol>
          )}
        </section>

        <aside className="tk-side">
          {o.deliveryMethod === 'DELIVERY' && ship && <Waybill ship={ship} address={addressLine(o.deliveryAddress)} />}
          {o.deliveryMethod === 'DELIVERY' && !ship && ships.data && ['READY_TO_DELIVER', 'DELIVERING'].includes(o.status) && (
            <div className="tk-box tk-box--soft"><span className="tk-box-h">{t('tk.ship.title')}</span><span>{t('tk.ship.waiting')}</span><span className="tk-muted">{addressLine(o.deliveryAddress)}</span></div>
          )}
          {o.deliveryMethod === 'PICKUP' && (
            <div className="tk-box tk-box--soft">
              <span className="tk-box-h">{t('tk.pickup.title')}</span>
              <span>{t('ft.campusAddress')}</span>
              {o.pickupStart && <span className="tk-row"><span>{t('tk.pickup.slot')}</span><b>{s.time(o.pickupStart)}</b></span>}
              <span className="tk-muted">{t('tk.pickup.code', { code: o.code })}</span>
            </div>
          )}
          <div className="tk-box">
            <span className="tk-box-h">{t('tk.inOrder')}</span>
            <b>{t(`ot.${o.type}`)} × {o.quantity}</b>
            {o.total !== null && <span className="tk-row tk-row--sum"><span>{t('tk.total')}</span><b className="vh-mono">{fmt(o.total)}</b></span>}
          </div>
        </aside>
      </div>
    </article>
  )
}

function Event({ event: e, first, when }: { event: TrackingEvent; first: boolean; when: string }) {
  const t = useT()
  const reasonText = useReasonText()
  const ship = e.kind === 'SHIPMENT'
  const bad = ship && TROUBLE.includes(e.status)
  return (
    <li className={`tk-ev${first ? ' first' : ''}${bad ? ' bad' : ''}`}>
      <span className="vh-mono tk-ev-time">{when}</span>
      <span className="tk-ev-dot" aria-hidden="true" />
      <span className="tk-ev-body">
        <span className="tk-ev-title">{t(ship ? `sp.status.${e.status}` : `os.${e.status}`)}</span>
        {ship && e.waybillCode && <span className="tk-muted">{t('tk.ev.waybill', { code: e.waybillCode })}</span>}
        {e.reason && <span className="tk-muted">{reasonText(e.reason)}</span>}
        {ship && e.carrier && <span className="tk-tag">{e.carrier}</span>}
      </span>
    </li>
  )
}

function Waybill({ ship, address }: { ship: Shipment; address: string }) {
  const t = useT()
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const id = window.setTimeout(() => setCopied(false), 2000)
    return () => window.clearTimeout(id)
  }, [copied])
  const link = webLink(ship.tracking_url)
  const copy = async () => {
    if (!ship.waybill_code) return
    try { await navigator.clipboard.writeText(ship.waybill_code); setCopied(true) } catch { /* no clipboard: the code is on screen */ }
  }
  return (
    <div className="tk-box tk-box--soft">
      <span className="tk-box-h">{t('tk.ship.title')}</span>
      <span className="tk-row"><span>{t('tk.ship.carrier')}</span><b>{ship.carrier}</b></span>
      {ship.waybill_code && <span className="tk-row"><span>{t('tk.ship.code')}</span><b className="vh-mono">{ship.waybill_code}</b></span>}
      <span className="tk-row"><span>{t('tk.ship.state')}</span><b>{t(`sp.status.${ship.status}`)}</b></span>
      {address && <span className="tk-muted">{address}</span>}
      {ship.mode === 'MOCK' && <span className="tk-muted">{t('sp.mockHelp')}</span>}
      <div className="tk-next-act">
        {ship.waybill_code && <button type="button" className="tk-btn tk-btn--sm" onClick={() => void copy()}>{copied ? t('tk.ship.copied') : t('tk.ship.copy')}</button>}
        {link && <a className="tk-btn tk-btn--sm" href={link} target="_blank" rel="noopener noreferrer">{t('tk.ship.track', { carrier: ship.carrier })}</a>}
      </div>
      <span className="tk-sr" role="status">{copied ? t('tk.ship.copied') : ''}</span>
    </div>
  )
}
