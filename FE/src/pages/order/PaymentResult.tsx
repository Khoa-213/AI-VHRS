import { useEffect, useState } from 'react'
import Page from '../../components/layout/Page'
import { useT } from '../../i18n'
import { Link, orderPath } from '../../router/router'
import { errText, getOrder, listPayments, orderErrorKey, refreshPayment, type Order } from '../../services/orders'
import { openAuth } from '../../store/authDialog'
import { useUser } from '../../store/store'
import { fmt } from '../../utils/format'
import './order.css'

/** Statuses that wait for a payment. */
const PAYING = ['AWAITING_DEPOSIT', 'AWAITING_FINAL_PAYMENT']
/** Statuses an order is in once the payment it waited for went through. Anything else (cancelled, rejected, not yet quoted) is not "paid". */
const PAID = ['CONFIRMED', 'AWAITING_ACCEPTANCE', 'READY_TO_DELIVER', 'DELIVERING', 'COMPLETED']
const EVERY_MS = 2500
const GIVE_UP_MS = 60_000
/** After this long the gateway is asked directly, once, in case its webhook is late. */
const REFRESH_AFTER_MS = 10_000
/** How long a webhook may still be on its way before the page says that nothing was received. */
const SETTLE_MS = 15_000

/**
 * paid: the order moved on. failed: the gateway reported a failed payment. cancelled: the customer left the gateway's page.
 * none: the order waits for a payment and no transaction is open (the last one was closed, e.g. by a change of delivery).
 * refund: money arrived on a transaction that no longer counted; it is not on the order and comes back.
 * closed: the order no longer takes a payment and nothing was received. slow: still waiting for the gateway.
 */
type State = 'checking' | 'paid' | 'failed' | 'cancelled' | 'none' | 'refund' | 'closed' | 'slow' | 'error'

/**
 * Where VNPay, MoMo and payOS send the customer back (`?order_id=<id>`, payOS adds `cancelled=1`). The gateway's own
 * query parameters are never trusted: the page only reads the order and its payments until the backend, told by the
 * gateway's webhook, has moved the order on.
 *
 * The verdict comes from the payments, not from the order's status alone (review 2026-11-29). Before, every order that was
 * not waiting for a payment read "payment received", a cancelled one included; a closed transaction read "payment failed,
 * no money was taken" although nothing had been paid, or although money HAD arrived on it; and money sent to an old link
 * left the page waiting for an order that would never update. Money the backend flagged (`needsRefund`) is now said plainly.
 */
export default function PaymentResult() {
  const t = useT()
  const user = useUser()
  const params = new URLSearchParams(window.location.search)
  const orderId = Number(params.get('order_id'))
  const cancelled = params.get('cancelled') === '1' || params.get('cancel') === 'true'
  const [state, setState] = useState<State>('checking')
  const [order, setOrder] = useState<Order | null>(null)
  /** Money that is not on the order and has not been sent back yet; `open`: the workshop already opened its refund. */
  const [stray, setStray] = useState<{ open: boolean } | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    if (!orderId || !user) return
    let stop = false
    let refreshed = false
    const began = Date.now()
    const tick = async () => {
      try {
        const o = await getOrder(orderId)
        if (stop) return
        setOrder(o)
        const pays = (await listPayments(orderId)).filter((p) => p.type !== 'REFUND')
        if (stop) return
        const waited = Date.now() - began
        const again = () => void window.setTimeout(() => void tick(), EVERY_MS)
        const owed = pays.filter((p) => p.needsRefund && p.refundState !== 'DONE')
        setStray(owed.length ? { open: owed.some((p) => p.refundState === 'IN_PROGRESS') } : null)

        if (!PAYING.includes(o.status)) {
          if (PAID.includes(o.status)) return setState('paid')        // money owed besides it is said under the result
          if (owed.length) return setState('refund')
          // Cancelled, rejected or not at a payment step. Money sent a moment ago may still be on its way to us.
          if (cancelled || waited >= SETTLE_MS) return setState('closed')
          return again()
        }
        // The order still waits. Money on a transaction that no longer counted does not pay it, and never will.
        if (owed.length) return setState('refund')
        const step = o.status === 'AWAITING_DEPOSIT' ? ['DEPOSIT'] : ['FINAL', 'SHIPPING']
        const last = pays.filter((p) => step.includes(p.type)).sort((a, b) => b.createdAt.localeCompare(a.createdAt) || b.id - a.id)[0]
        if (last?.status === 'FAILED') return setState('failed')
        if (!last || last.status !== 'PENDING') {
          // No transaction is open: the last one was closed (a new attempt, another way to receive the order) or the
          // customer left the gateway. That is not a failed payment, and nothing says money was taken.
          if (cancelled) return setState('cancelled')
          if (waited >= SETTLE_MS) return setState('none')
          return again()
        }
        if (last.mode !== 'MOCK' && !refreshed && (cancelled || waited >= REFRESH_AFTER_MS)) {
          refreshed = true
          // An unreachable gateway is not a failed payment: the webhook still decides.
          await refreshPayment(last.id).catch(() => undefined)
          if (!stop) window.setTimeout(() => void tick(), 0)
          return
        }
        if (cancelled && refreshed) return setState('cancelled')
        if (waited >= GIVE_UP_MS) return setState('slow')
        again()
      } catch (e) {
        if (stop) return
        setErr(orderErrorKey(e))
        setState('error')
      }
    }
    void tick()
    return () => {
      stop = true
    }
  }, [orderId, user, cancelled])

  if (!orderId) {
    return (
      <Page label="Payment" width={720}>
        <div className="vh-panel" style={{ alignItems: 'flex-start' }}>
          <h1 className="vh-h1">{t('pr.noOrder')}</h1>
          <Link to="/account/orders" className="vh-btn vh-btn--primary">{t('pr.myOrders')}</Link>
        </div>
      </Page>
    )
  }

  if (!user) {
    return (
      <Page label="Payment" width={720}>
        <div className="vh-panel" style={{ alignItems: 'flex-start' }}>
          <h1 className="vh-h1">{t('pr.signIn')}</h1>
          <p className="vh-lede">{t('pr.signInBody')}</p>
          <button className="vh-btn vh-btn--primary" onClick={() => openAuth('login', window.location.pathname + window.location.search)}>{t('pr.signInBtn')}</button>
        </div>
      </Page>
    )
  }

  const deposit = order?.status === 'CONFIRMED' || order?.status === 'AWAITING_DEPOSIT'
  const paying = !!order && PAYING.includes(order.status)
  const back = order && PAYING.includes(order.status)
    ? (order.status === 'AWAITING_DEPOSIT' ? orderPath(orderId, 'deposit') : orderPath(orderId, 'payment'))
    : orderPath(orderId, 'review')

  return (
    <Page label="Payment" width={720}>
      <div className="vh-panel" style={{ alignItems: 'flex-start' }}>
        {order && <span className="vh-eyebrow">{order.code}</span>}

        {state === 'checking' && (
          <div className="vh-stack" role="status" aria-live="polite">
            <h1 className="vh-h1">{t('pr.checking')}</h1>
            <p className="vh-lede">{t('pr.checkingBody')}</p>
          </div>
        )}

        {state === 'paid' && order && (
          <div className="pay-done">
            <span className="pay-done-icon">
              <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                <path d="M20 6 9 17l-5-5" />
              </svg>
            </span>
            <h2>{t(deposit ? 'dp.received' : 'pr.paid')}</h2>
            <p>{deposit ? t('dp.receivedBody', { amount: fmt(order.depositAmount ?? 0), id: order.code }) : t('pr.paidBody', { id: order.code })}</p>
            {stray && <p role="status">{t(stray.open ? 'pr.extraRefundOpen' : 'pr.extraRefund')}</p>}
            <div className="pay-done-actions">
              <Link to={orderPath(orderId, 'review')} className="vh-btn vh-btn--white vh-btn--md">{t('dp.viewOrder')}</Link>
            </div>
          </div>
        )}

        {(state === 'failed' || state === 'cancelled') && (
          <div className="vh-stack">
            <h1 className="vh-h1">{t(state === 'cancelled' ? 'pr.cancelled' : 'pr.failed')}</h1>
            <p className="vh-lede">{t('pr.failedBody')}</p>
            <Link to={back} className="vh-btn vh-btn--primary">{t('pr.tryAgain')}</Link>
          </div>
        )}

        {state === 'none' && (
          <div className="vh-stack">
            <h1 className="vh-h1">{t('pr.none')}</h1>
            <p className="vh-lede">{t('pr.noneBody')}</p>
            <Link to={back} className="vh-btn vh-btn--primary">{t('pr.payNow')}</Link>
          </div>
        )}

        {state === 'refund' && order && (
          <div className="vh-stack" role="status">
            <h1 className="vh-h1">{t('pr.refund')}</h1>
            <p className="vh-lede">{t(paying ? 'pr.refundBodyOpen' : 'pr.refundBodyClosed', { id: order.code })}</p>
            <p className="vh-lede">{t(stray?.open ? 'pr.refundOpen' : 'pr.refundDue')}</p>
            <div className="pay-done-actions">
              {paying && <Link to={back} className="vh-btn vh-btn--primary">{t('pr.payAgain')}</Link>}
              <Link to={orderPath(orderId, 'review')} className={`vh-btn ${paying ? 'vh-btn--ghost' : 'vh-btn--primary'}`}>{t('dp.viewOrder')}</Link>
            </div>
          </div>
        )}

        {state === 'closed' && order && (
          <div className="vh-stack">
            <h1 className="vh-h1">{t('pr.closed')}</h1>
            <p className="vh-lede">{t('pr.closedBody', { id: order.code })}</p>
            <Link to={orderPath(orderId, 'review')} className="vh-btn vh-btn--primary">{t('dp.viewOrder')}</Link>
          </div>
        )}

        {state === 'slow' && (
          <div className="vh-stack">
            <h1 className="vh-h1">{t('pr.slow')}</h1>
            <p className="vh-lede">{t('pr.slowBody')}</p>
            <Link to={orderPath(orderId, 'review')} className="vh-btn vh-btn--primary">{t('dp.viewOrder')}</Link>
          </div>
        )}

        {state === 'error' && (
          <div className="vh-stack">
            <h1 className="vh-h1">{t('pr.error')}</h1>
            <p className="lg-error" role="alert">{errText(t, err)}</p>
            <Link to={orderPath(orderId, 'review')} className="vh-btn vh-btn--primary">{t('dp.viewOrder')}</Link>
          </div>
        )}
      </div>
    </Page>
  )
}
