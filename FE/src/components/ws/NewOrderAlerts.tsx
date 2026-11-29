import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { BellRinging, X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { navigate } from '../../router/router'
import { listWork, type WorkOrder } from '../../services/workshop'
import { useOnNotification } from '../../store/notifications'
import './new-order-alerts.css'

const POLL_MS = 20000
const MAX_CARDS = 3
const TITLE_MARK = /^\(\d+\)\s/

type Card = Pick<WorkOrder, 'id' | 'code' | 'customerName'>

/** The pool: SUBMITTED orders nobody has claimed yet (read by the API, so a claimed order leaves it for everyone). */
const readPool = async (): Promise<Card[]> =>
  (await listWork({ unassigned: true, status: 'SUBMITTED', pageSize: 100 })).items
    .map(({ id, code, customerName }) => ({ id, code, customerName }))

const canNotify = () => typeof window !== 'undefined' && 'Notification' in window

// The "orders already waiting" line shows once per browser session, not on every page change.
const BACKLOG_KEY = 'ws-backlog-shown'
const backlogShown = () => { try { return sessionStorage.getItem(BACKLOG_KEY) === '1' } catch { return false } }
const markBacklogShown = () => { try { sessionStorage.setItem(BACKLOG_KEY, '1') } catch { /* private mode: shows again */ } }

/**
 * Tells Staff and Managers about new orders that nobody has claimed, so none is missed:
 * - a card per new order (top right, stays until closed, opened or claimed by anybody),
 * - the number of unclaimed orders in the tab title, "(2) ...",
 * - a desktop notification while the tab is hidden, once the person allowed it.
 * A card disappears on every screen as soon as the order leaves the pool, so nobody is told about an order a colleague took.
 * Mounted once in the workshop `Shell`.
 */
export default function NewOrderAlerts() {
  const t = useT()
  const [pool, setPool] = useState<Card[] | null>(null)
  const [cards, setCards] = useState<Card[]>([])
  const [permission, setPermission] = useState(() => (canNotify() ? Notification.permission : 'denied'))
  const [backlog, setBacklog] = useState(false)
  const seen = useRef<Set<number> | null>(null)

  const check = useCallback(async () => {
    let now: Card[]
    try { now = await readPool() } catch { return }
    const ids = new Set(now.map((o) => o.id))
    setPool(now)
    setCards((list) => list.filter((c) => ids.has(c.id)))          // taken by someone, cancelled or answered: gone
    if (seen.current === null) {                                     // first read: one line for what was already waiting
      seen.current = ids
      setBacklog(now.length > 0 && !backlogShown())
      return
    }
    const fresh = now.filter((o) => !seen.current!.has(o.id))
    seen.current = ids
    if (!fresh.length) return
    const newestFirst = [...fresh].reverse()                          // the API lists the pool oldest first
    setCards((list) => [...newestFirst, ...list.filter((c) => !fresh.some((f) => f.id === c.id))])
    window.dispatchEvent(new Event('staff-queue-changed'))           // the sidebar count follows at once
    if (canNotify() && Notification.permission === 'granted' && document.hidden) {
      for (const o of fresh.slice(0, MAX_CARDS)) {
        const n = new Notification(t('wk.new.title', { code: o.code }), { body: o.customerName || t('wk.new.body'), tag: `order-${o.id}` })
        n.onclick = () => { window.focus(); navigate(`/staff/review/${o.id}`); n.close() }
      }
    }
  }, [t])

  useEffect(() => {
    void check()
    const timer = window.setInterval(() => void check(), POLL_MS)
    const onVisible = () => { if (!document.hidden) void check() }
    const onChanged = () => void check()
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('staff-queue-changed', onChanged)          // a claim on the queue page: drop its card now
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('staff-queue-changed', onChanged)
    }
  }, [check])

  useOnNotification(useCallback(() => void check(), [check]))

  // "(n) " in front of the tab title while orders wait; the pages keep setting their own titles.
  const waiting = pool?.length ?? 0
  useEffect(() => {
    const apply = () => {
      const base = document.title.replace(TITLE_MARK, '')
      const next = waiting > 0 ? `(${waiting}) ${base}` : base
      if (document.title !== next) document.title = next
    }
    apply()
    const titleEl = document.querySelector('title')
    const watch = titleEl ? new MutationObserver(apply) : null
    if (titleEl) watch!.observe(titleEl, { childList: true })
    return () => { watch?.disconnect(); document.title = document.title.replace(TITLE_MARK, '') }
  }, [waiting])

  const dismiss = (id: number) => setCards((list) => list.filter((c) => c.id !== id))
  const open = (id: number) => { dismiss(id); navigate(`/staff/review/${id}`) }
  const allow = () => { void Notification.requestPermission().then(setPermission) }

  const closeBacklog = () => { setBacklog(false); markBacklogShown() }
  const showBacklog = backlog && waiting > 0 && !cards.length
  if (!cards.length && !showBacklog) return null
  const shown = cards.slice(0, MAX_CARDS)
  const more = cards.length - shown.length

  // Portalled to <body>: inside `.ws` the Staff glass theme restyles every card (translucent), which an alert must not be.
  return createPortal(
    <section className="nwo" aria-label={t('wk.new.region')} aria-live="polite">
      {showBacklog && (
        <article className="nwo-card">
          <span className="nwo-icon" aria-hidden><BellRinging size={20} weight="fill" /></span>
          <div className="nwo-text">
            <b>{t('wk.new.backlog', { n: waiting })}</b>
          </div>
          <div className="nwo-actions">
            <button type="button" className="nwo-open" onClick={() => { closeBacklog(); navigate('/staff/review?scope=pool') }}>{t('wk.new.openQueue')}</button>
          </div>
          <button type="button" className="nwo-x" aria-label={t('wk.new.closeAll')} onClick={closeBacklog}><X size={14} aria-hidden /></button>
        </article>
      )}
      {shown.map((o) => (
        <article key={o.id} className="nwo-card">
          <span className="nwo-icon" aria-hidden><BellRinging size={20} weight="fill" /></span>
          <div className="nwo-text">
            <b>{t('wk.new.title', { code: o.code })}</b>
            <span>{o.customerName || t('wk.new.body')}</span>
            <small>{t('wk.unclaimed')}</small>
          </div>
          <div className="nwo-actions">
            <button type="button" className="nwo-open" onClick={() => open(o.id)}>{t('wk.new.open')}</button>
          </div>
          <button type="button" className="nwo-x" aria-label={t('wk.new.close', { code: o.code })} onClick={() => dismiss(o.id)}><X size={14} aria-hidden /></button>
        </article>
      ))}
      {more > 0 && (
        <button type="button" className="nwo-more" onClick={() => { setCards([]); navigate('/staff/review?scope=pool') }}>
          {t('wk.new.more', { n: more })}
        </button>
      )}
      {canNotify() && permission === 'default' && (
        <button type="button" className="nwo-allow" onClick={allow}>{t('wk.new.allow')}</button>
      )}
    </section>,
    document.body,
  )
}
