import { useEffect, useState } from 'react'
import { ORDER_HREF } from '../../constants'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import { Link } from '../../router/router'
import { deleteOrder, listOrders, orderErrorKey, type Order, errText } from '../../services/orders'
import { fmt } from '../../utils/format'
import { draftPathFor } from '../create-order/draft'
import './drafts.css'

function ago(iso: string, locale: string) {
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' })
  const s = Math.round((new Date(iso).getTime() - Date.now()) / 1000)
  const a = Math.abs(s)
  if (a < 45) return rtf.format(0, 'second')
  if (a < 3600) return rtf.format(Math.round(s / 60), 'minute')
  if (a < 86400) return rtf.format(Math.round(s / 3600), 'hour')
  return rtf.format(Math.round(s / 86400), 'day')
}

function summary(o: Order, t: ReturnType<typeof useT>): string {
  // The list does not carry the inputs, so a draft is named by its type and size.
  const chars = o.charCount ? ` · ${t('dr.chars', { n: o.charCount })}` : ''
  return `${t(`ot.${o.type}`)}${chars}`
}

const PAGE = 12
type When = 'today' | 'week' | 'older'
function whenOf(iso: string): When {
  const d = new Date(iso)
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  if (d >= start) return 'today'
  return Date.now() - d.getTime() < 7 * 86400000 ? 'week' : 'older'
}

/**
 * The customer's unsent orders. They are drafts on the server, so any device sees them. Kept short (owner, 2026-12-03:
 * "the drafts page runs too long"): one line per draft, grouped by when it was saved, twelve to a page, the ways to start
 * something new as two plain links on top, and "Delete" only on the row under the pointer or the keyboard.
 */
export default function DraftsSection({ onCount }: { onCount?: (n: number) => void }) {
  const t = useT()
  const locale = useLocale()
  const [page, setPage] = useState(1)
  const list = useAsync(() => listOrders({ status: 'DRAFT', page, pageSize: PAGE }), [page])
  const [confirming, setConfirming] = useState<number | null>(null)
  const [err, setErr] = useState('')
  const drafts = list.data?.items ?? []
  const total = list.data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE))

  useEffect(() => {
    if (list.data) onCount?.(list.data.total)
  }, [list.data, onCount])

  useEffect(() => {
    if (confirming === null) return
    const h = window.setTimeout(() => setConfirming(null), 4000)
    return () => window.clearTimeout(h)
  }, [confirming])

  const remove = async (id: number) => {
    setErr('')
    try {
      await deleteOrder(id)
      setConfirming(null)
      // the last draft of a later page: go back one page instead of showing an empty one
      if (drafts.length === 1 && page > 1) setPage(page - 1)
      else await list.reload()
    } catch (e) {
      setErr(orderErrorKey(e))
    }
  }

  const groups = (['today', 'week', 'older'] as When[])
    .map((w) => ({ w, items: drafts.filter((d) => whenOf(d.savedAt) === w) }))
    .filter((g) => g.items.length)

  return (
    <div className="dr-section">
      <div className="dr-bar">
        <span className="vh-mono dr-count">{list.data ? t('dr.count', { n: total }) : ''}</span>
        <span className="dr-links">
          <Link to="/studio" className="dr-link" title={t('dr.studioBody')}>{t('dr.studio')}</Link>
          <Link to={ORDER_HREF} className="dr-link dr-link--main">+ {t('dr.newOrder')}</Link>
        </span>
      </div>
      {list.loading && !list.data && <p className="vh-lede" role="status">{t('co.loading')}</p>}
      {!!list.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(list.error))}</p>}
      {err && <p className="lg-error" role="alert">{errText(t, err)}</p>}
      {groups.map((g) => (
        <section key={g.w} className="dr-group" aria-label={t(`dr.g.${g.w}`)}>
          <h3 className="dr-group-title">{t(`dr.g.${g.w}`)}</h3>
          <ul className="dr-list" aria-label={t('dr.listAria')}>
            {g.items.map((d) => {
              const asking = confirming === d.id
              const est = d.estMax !== null
                ? (d.estMin === d.estMax ? fmt(d.estMax) : `${fmt(d.estMin ?? 0)} – ${fmt(d.estMax)}`)
                : t('dr.noEstimate')
              return (
                <li key={d.id} className={`dr-item${asking ? ' asking' : ''}`}>
                  <Link to={draftPathFor(d.id)} className="dr-main">
                    <span className="dr-name">{summary(d, t)}</span>
                    <span className="vh-mono dr-code">{d.code}</span>
                    <span className="dr-when">{ago(d.savedAt, locale)}</span>
                    <span className="vh-mono dr-est">{est}</span>
                  </Link>
                  <span className="dr-side">
                    {asking ? (
                      <span className="dr-confirm" role="alert">
                        <span>{t('dr.confirm')}</span>
                        <button className="dr-btn dr-btn--danger" onClick={() => void remove(d.id)}>{t('dr.yes')}</button>
                        <button className="dr-btn" onClick={() => setConfirming(null)}>{t('dr.no')}</button>
                      </span>
                    ) : (
                      <>
                        <button className="dr-btn dr-del" onClick={() => setConfirming(d.id)}>{t('dr.delete')}</button>
                        <Link to={draftPathFor(d.id)} className="dr-go">{t('dr.continue')} →</Link>
                      </>
                    )}
                  </span>
                </li>
              )
            })}
          </ul>
        </section>
      ))}
      {!list.loading && !drafts.length && <p className="dr-empty-note">{t('dr.emptyBody')}</p>}
      {pages > 1 && (
        <div className="ac-pager">
          <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t('acct.o.prev')}</button>
          <span className="vh-mono">{page} / {pages}</span>
          <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t('acct.o.next')}</button>
        </div>
      )}
    </div>
  )
}
