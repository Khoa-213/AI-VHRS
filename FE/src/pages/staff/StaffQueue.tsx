import { useEffect, useLayoutEffect, useRef } from 'react'
import { CaretLeft, CaretRight, MagnifyingGlass, X } from '@phosphor-icons/react'
import Shell from '../../components/ws/Shell'
import { useAsync } from '../../hooks/useAsync'
import { useDebounced } from '../../hooks/useDebounced'
import { useLocale, useT } from '../../i18n'
import { Link, navigate, useSearch } from '../../router/router'
import { errText, orderErrorKey, type OrderStatus } from '../../services/orders'
import { listWork, queueCounts, type WorkOrder } from '../../services/workshop'
import { useOnNotification } from '../../store/notifications'
import OrderDetail from './OrderDetail'

const GROUPS: { id: string; statuses: OrderStatus[] }[] = [
  { id: 'intake', statuses: ['SUBMITTED'] },
  { id: 'sketch', statuses: ['ACCEPTED'] },
  { id: 'customer', statuses: ['NEED_INFO', 'AWAITING_PRIVACY', 'QUOTED', 'AWAITING_DEPOSIT', 'AWAITING_ACCEPTANCE', 'AWAITING_FINAL_PAYMENT'] },
  { id: 'production', statuses: ['CONFIRMED', 'READY_TO_DELIVER', 'DELIVERING'] },
  { id: 'closed', statuses: ['COMPLETED', 'CANCELLED', 'REJECTED'] },
]
const PAGE = 20

/** Where each group's pill last stood: the queue is drawn again when the address changes, and the pill slides from there. */
const lastThumb = new Map<string, [number, number]>()

/** A pill that slides under the pressed button of a group (owner 2026-12-06). The group gets `--tx` / `--tw` from the
    pressed button; `data-ready` turns the slide on once the pill stands somewhere, so it never slides in from the edge. */
function useThumb<T extends HTMLElement>(name: string, deps: unknown[]) {
  const ref = useRef<T>(null)
  useLayoutEffect(() => {
    const box = ref.current
    if (!box) return
    const set = (x: number, w: number) => { box.style.setProperty('--tx', `${x}px`); box.style.setProperty('--tw', `${w}px`) }
    const place = () => {
      const on = box.querySelector<HTMLElement>('[aria-pressed="true"]')
      if (!on) return
      const was = lastThumb.get(name)
      if (!('ready' in box.dataset) && was) {
        set(...was)
        void box.offsetWidth
        box.dataset.ready = ''
      }
      set(on.offsetLeft, on.offsetWidth)
      lastThumb.set(name, [on.offsetLeft, on.offsetWidth])
    }
    place()
    const frame = requestAnimationFrame(() => { box.dataset.ready = '' })
    const watch = new ResizeObserver(place)
    watch.observe(box)
    box.querySelectorAll('button').forEach((b) => watch.observe(b))
    return () => { cancelAnimationFrame(frame); watch.disconnect() }
  }, deps)
  return ref
}
/** The four stages an open order goes through: one shows at a time, each paged on its own (owner 2026-12-06: the
    groups of one shared page showed "on another page" and grew long together). */
const OPEN_STAGES = ['intake', 'sketch', 'customer', 'production']

/** Same Staff frame and order detail, with a server-paged pool and personal workflow. */
export default function StaffQueue({ id }: { id?: number }) {
  const t = useT()
  const locale = useLocale()
  const search = useSearch()
  const params = new URLSearchParams(search)
  const scope = params.get('scope') === 'mine' ? 'mine' : 'pool'
  const asked = GROUPS.some((g) => g.id === params.get('stage')) ? params.get('stage')! : null
  const query = params.get('q') ?? ''
  const q = useDebounced(query, 250)
  const page = Math.max(1, Math.floor(Number(params.get('page')) || 1))
  const ids = (params.get('ids') ?? '').split(',').map(Number).filter((n) => Number.isSafeInteger(n) && n > 0).slice(0, 100)
  const batch = ids.length > 0
  const counts = useAsync(queueCounts, [], 15000, { cache: 'queue-counts' })
  const groupCount = (statuses: OrderStatus[]) => statuses.reduce((sum, s) => sum + (counts.data?.mine[s] ?? 0), 0)
  const countOf = (id: string) => groupCount(GROUPS.find((g) => g.id === id)!.statuses)
  // No stage in the address (or the old "open" view): the first stage that has orders.
  const stage = asked ?? (counts.data ? OPEN_STAGES.find((g) => countOf(g) > 0) ?? 'intake' : 'intake')
  const statuses: OrderStatus[] = scope === 'pool' && !batch ? ['SUBMITTED'] : GROUPS.find((g) => g.id === stage)!.statuses
  const key = JSON.stringify([scope, stage, q, page, ids])
  const list = useAsync(async () => ({ key, ...await listWork({
    unassigned: !batch && scope === 'pool', mine: !batch && scope === 'mine',
    status: batch ? undefined : q.trim() ? (scope === 'pool' ? ['SUBMITTED'] : undefined) : statuses,
    q, page, pageSize: PAGE, orderIds: batch ? ids : undefined,
  }) }), [key], 15000)
  const current = list.data?.key === key ? list.data : null
  const scroll = useRef<HTMLDivElement>(null)
  const position = useRef({ top: 0, window: 0 })
  const returnTo = `/staff/review${search}`
  // `close`: the Pool / Mine switch shows that side's list and shuts the open order (owner 2026-12-06: switching to the
  // pool must show the unclaimed orders, not keep an order open).
  const change = (values: Record<string, string | null>, close = false) => {
    const next = new URLSearchParams(search)
    next.delete('page')
    for (const [name, value] of Object.entries(values)) value === null ? next.delete(name) : next.set(name, value)
    navigate(`/staff/review${id && !close ? `/${id}` : ''}?${next}`, { replace: !!values.q || values.q === '' })
    position.current = { top: 0, window: 0 }
  }
  const scopeThumb = useThumb<HTMLDivElement>('scope', [scope, batch, counts.data, locale])
  const stageThumb = useThumb<HTMLDivElement>('stage', [stage, q, counts.data, locale, scope])
  const reload = () => { void list.reload(); void counts.reload(); window.dispatchEvent(new Event('staff-queue-changed')) }
  useOnNotification(reload)
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      if (id) { document.querySelector('.ws-staff>.app2')?.scrollTo({ top: 0 }); return }
      if (scroll.current) scroll.current.scrollTop = position.current.top
      document.querySelector('.ws-staff>.app2')?.scrollTo({ top: position.current.window })
    })
    return () => cancelAnimationFrame(frame)
  }, [id])
  useEffect(() => {
    if (current && page > 1 && !current.items.length) change({ page: String(Math.max(1, Math.ceil(current.total / PAGE))) })
  }, [current, page])

  const mineOpen = groupCount(GROUPS.filter((g) => g.id !== 'closed').flatMap((g) => g.statuses))
  const now = Date.now()
  const row = (o: WorkOrder) => {
    const sent = new Date(o.submittedAt ?? o.createdAt)
    const minutes = Math.max(0, Math.floor((now - sent.getTime()) / 60000))
    const wait = minutes < 60 ? t('staff.queue.waitMinutes', { n: minutes }) : minutes < 1440
      ? t('staff.queue.waitHours', { n: Math.floor(minutes / 60) }) : t('staff.queue.waitDays', { n: Math.floor(minutes / 1440) })
    const time = sent.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' })
    const date = sent.toDateString() === new Date(now).toDateString()
      ? t('staff.queue.today', { time }) : sent.toLocaleString(locale, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
    // Two lines: the code and how long it has waited, then the customer and where the order stands (the pool: when it came in).
    return <li key={o.id}><Link to={`/staff/review/${o.id}${search}`} className={`ol-row sq-row${id === o.id ? ' on' : ''}`} aria-current={id === o.id ? 'page' : undefined} title={date} onClick={() => {
      position.current = { top: scroll.current?.scrollTop ?? 0, window: document.querySelector('.ws-staff>.app2')?.scrollTop ?? 0 }
    }}><span className="ol-row-top"><b>{o.code}</b></span>
      <span className="ol-row-meta">{o.customerName} · {scope === 'mine' && !batch ? t(`os.${o.status}`) : date}</span>
      <span className={`ol-age${minutes >= 2880 ? ' late' : ''}`}>{wait}</span>
    </Link></li>
  }
  const rows = current?.items ?? []
  const title = batch ? t('staff.queue.batchTitle') : q.trim() ? t('wk.ol.searchTitle') : null
  const board = scope === 'mine' && !batch

  return <Shell area="staff" active="review" loading={!list.data && !list.error} title={t('wk.title')} tools={<div ref={scopeThumb} className="ol-scope sq-scope sq-pills" role="group" aria-label={t('wk.ol.scope')}>
          <span className="sq-thumb" aria-hidden />
          {(['pool', 'mine'] as const).map((s) => <button key={s} aria-pressed={scope === s && !batch} className={scope === s && !batch ? 'on' : ''} onClick={() => change({ scope: s, stage: null, q: null, ids: null }, true)}>
            {t(`wk.ol.${s}`)} {counts.data && <span className="ol-scope-count">{s === 'pool' ? counts.data.pool : mineOpen}</span>}
          </button>)}
        </div>}>
    <div className="sq-bar">
      {board && <div ref={stageThumb} className="sq-stages sq-pills" role="group" aria-label={t('wk.ol.stages')}>
        <span className="sq-thumb" aria-hidden />
        {[...OPEN_STAGES, 'closed'].map((g) => {
          const n = countOf(g)
          const on = !q.trim() && stage === g
          return <button key={g} type="button" aria-pressed={on} className={`sq-stage${on ? ' on' : ''}${n ? '' : ' zero'}${g === 'closed' ? ' closed' : ''}`} onClick={() => change({ stage: g, q: null })}>
            {t(`wk.ol.g.${g}`)}{counts.data && <span className="n">{n}</span>}
          </button>
        })}
      </div>}
      <label className="ol-search"><MagnifyingGlass size={16} aria-hidden /><input type="search" maxLength={100} value={query} placeholder={t('wk.search')} aria-label={t('wk.search')} onChange={(e) => change({ q: e.target.value })} />
        {query && <button type="button" className="ol-clear" aria-label={t('wk.ol.clearSearch')} onClick={() => change({ q: null })}><X size={15} aria-hidden /></button>}
      </label>
    </div>
    {batch && <p className="sub">{t('staff.queue.batch', { n: ids.length })} <button className="link" onClick={() => change({ ids: null })}>{t('staff.queue.allQueue')}</button></p>}
    {!!(list.error || counts.error) && <p className="lg-error" role="alert">{errText(t, orderErrorKey(list.error || counts.error))}</p>}
    <div className={`wk-layout sq${!id ? ' staff-board staff-board-single staff-intake-list' : ''}`}>
      <aside className="ol" aria-label={t('wk.queue')}>
        <div className="ol-scroll" ref={scroll} aria-busy={!current}>
          {!current && !list.error && <p className="sub" role="status">{t('co.loading')}</p>}
          {current && <section className="ol-sec">
            {title && <h3><span className="ol-sec-head static"><span>{title}</span><em className="ol-count">{current.total}</em></span></h3>}
            <ul>{rows.map(row)}</ul>
            {!rows.length && <p className="ol-empty">{t(q.trim() ? 'wk.ol.noMatch' : 'wk.ol.empty')}</p>}
          </section>}
        </div>
        {current && <div className="ol-foot staff-queue-pages"><span>{t('staff.queue.page', { page, pages: Math.max(1, Math.ceil(current.total / PAGE)), total: current.total })}</span><div>
          <button className="ol-more" aria-label={t('staff.queue.prev')} disabled={page <= 1} onClick={() => change({ page: String(page - 1) })}><CaretLeft size={16} aria-hidden /></button>
          <button className="ol-more" aria-label={t('staff.queue.next')} disabled={page * PAGE >= current.total} onClick={() => change({ page: String(page + 1) })}><CaretRight size={16} aria-hidden /></button>
        </div></div>}
      </aside>
      <section className="wk-detail">{id && <OrderDetail key={id} id={id} onChanged={reload} returnTo={returnTo} />}</section>
    </div>
  </Shell>
}
