import { MagnifyingGlass, X } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import Shell from '../../components/ws/Shell'
import type { Job as JobFn } from '../../services/async'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import { Link, navigate } from '../../router/router'
import { allPages } from '../../services/api'
import { orderErrorKey, errText } from '../../services/orders'
import {
  listJobs, listTechnicians, orderJobs, rescheduleJob, scheduleQueue, unscheduleJob, type Job, type QueueRow,
} from '../../services/workshop'
import ScheduleCalendar from './ScheduleCalendar'
import ScheduleOrderBrief from './ScheduleOrderBrief'
import { ReasonPicks } from './managerKit'

/** `eta` is the backend's own order (nearest delivery first); the other two go by when the order was confirmed. */
const SORTS = ['eta', 'newest', 'oldest'] as const
type Sort = (typeof SORTS)[number]
const sortQueue = (rows: QueueRow[], sort: Sort) => {
  if (sort === 'eta') return rows
  const at = (r: QueueRow) => (r.confirmedAt ? Date.parse(r.confirmedAt) : 0)
  const dir = sort === 'newest' ? -1 : 1
  return [...rows].sort((a, b) => dir * (at(a) - at(b) || a.orderId - b.orderId))
}

/** Lower case without Vietnamese marks, so "hoang" finds "Hoàng" and "dang" finds "Đặng". */
const plain = (x: string) => x.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase()
/** The queue rows whose code or customer holds every word typed (owner 2026-12-08). */
const searchQueue = (rows: QueueRow[], q: string) => {
  const words = plain(q).split(/\s+/).filter(Boolean)
  if (!words.length) return rows
  return rows.filter((r) => { const hay = plain(`${r.code} ${r.customerName ?? ''}`); return words.every((w) => hay.includes(w)) })
}

/** Manager only: paid orders waiting for a technician and a time slot, the robot optional (FR-40 to FR-42, migration 0032). This only writes the schedule; nothing contacts a robot. */
export default function Schedule({ id }: { id?: number }) {
  const t = useT()
  // Every page: sorting one page alone would leave the newest order on a later one.
  const queue = useAsync(() => allPages(scheduleQueue, 50), [], 30000, { cache: 'schedule-queue' })
  const [sort, setSort] = useState<Sort>('eta')
  const [q, setQ] = useState('')
  const all = sortQueue(queue.data ?? [], sort)
  const rows = searchQueue(all, q)
  const locale = useLocale()
  const [version, setVersion] = useState(0)
  // The order's details open over the page, only on request; opening another order closes them.
  // Any order: "View details" opens the one being booked, a block on the calendar opens its own (owner 2026-12-09).
  const [detailFor, setDetailFor] = useState<{ id: number; code: string } | null>(null)
  const changed = () => {
    setVersion((v) => v + 1)
    void queue.reload()
  }
  const current = all.find((r) => r.orderId === id)
  useEffect(() => { setDetailFor(null) }, [id])
  return (
    <Shell
      area="manager" active="schedule" loading={!queue.data && !queue.error} title={t('wk.scheduleTitle')} lede={t('wk.scheduleLede')}
      tools={id ? <button type="button" className="vh-btn vh-btn--primary vh-btn--md sd-brief-open" onClick={() => setDetailFor({ id, code: current?.code ?? t('wk.orderN', { id }) })}>{t('wk.sched.viewDetail')}</button> : undefined}
    >
      <div className="wk-layout">
        <aside className="wk-list" aria-label={t('wk.scheduleQueue')}>
          <h2 className="wk-list-title">{t('wk.scheduleQueue')}</h2>
          <label className="vh-label">
            {t('wk.sched.sort')}
            <select className="vh-select" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
              {SORTS.map((s) => <option key={s} value={s}>{t(`wk.sched.sort.${s}`)}</option>)}
            </select>
          </label>
          <label className="ol-search sd-search">
            <MagnifyingGlass size={16} aria-hidden />
            <input type="search" maxLength={100} value={q} placeholder={t('wk.search')} aria-label={t('wk.search')} onChange={(e) => setQ(e.target.value)} />
            {q && <button type="button" className="ol-clear" aria-label={t('wk.ol.clearSearch')} onClick={() => setQ('')}><X size={15} aria-hidden /></button>}
          </label>
          {!!queue.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(queue.error))}</p>}
          {queue.loading && !queue.data && <p className="sd-sub" role="status">{t('co.loading')}</p>}
          <ul>
            {rows.map((r) => (
              <li key={r.orderId}>
                <Link to={`/staff/schedule/${r.orderId}`} className={`wk-item${r.orderId === id ? ' on' : ''}`}>
                  <span className="wk-item-main">
                    <b>{r.code}</b>
                    <span>{r.customerName} · {t(`ot.${r.type}`)} × {r.quantity}{r.copies < r.quantity && ` · ${t('wk.sched.rewriteCopies', { n: r.copies, total: r.quantity })}`}</span>
                    <span>{r.eta ? t('wk.cal.etaOn', { date: new Date(`${r.eta}T00:00:00Z`).toLocaleDateString(locale, { timeZone: 'UTC', day: '2-digit', month: '2-digit' }) }) : t('wk.cal.noEta')}</span>
                  </span>
                  <span className="wk-item-side">
                    <span className="chip info">{t(`wk.ps.${r.production}`)}</span>
                    {r.durationMin !== null && <span className="mono">{t('wk.minutes', { n: r.durationMin })}</span>}
                  </span>
                </Link>
              </li>
            ))}
            {queue.data && !all.length && <li className="sd-sub">{t('wk.scheduleNone')}</li>}
            {!!all.length && !rows.length && <li className="sd-sub" role="status">{t('wk.sched.noMatch', { q: q.trim() })}</li>}
          </ul>
        </aside>
        <section className="wk-detail">
          <div className="wk-order">
            {/* Keys differ from the calendar's: siblings with the same key are not replaced, so the order before stayed under it. */}
            <ScheduleCalendar
              key={`cal-${id ?? 'all'}`}
              order={id ? { id, code: current?.code ?? t('wk.orderN', { id }) } : undefined}
              version={version}
              onOpenOrder={setDetailFor}
              onBooked={() => {
                changed()
                navigate('/staff/schedule')
              }}
            />
            {id ? <OrderJobs id={id} version={version} onChanged={changed} /> : <UpcomingJobs version={version} onChanged={changed} />}
          </div>
        </section>
      </div>
      {detailFor && (
        <ScheduleOrderBrief key={detailFor.id} id={detailFor.id} code={detailFor.code} onClose={() => setDetailFor(null)} />
      )}
    </Shell>
  )
}

function UpcomingJobs({ version, onChanged }: { version: number; onChanged: () => void }) {
  const t = useT()
  const jobs = useAsync(() => listJobs({ status: ['SCHEDULED', 'PREPARING', 'WRITING', 'PAUSED'] }), [version], 30000)
  return (
    <section className="wk-block">
      <h3>{t('wk.upcoming')}</h3>
      {jobs.data && !jobs.data.items.length && <p className="sd-sub">{t('wk.noJobs')}</p>}
      <JobList jobs={jobs.data?.items ?? []} onChanged={onChanged} />
    </section>
  )
}

function JobList({ jobs, onChanged }: { jobs: Job[]; onChanged: () => void }) {
  const t = useT()
  const locale = useLocale()
  const techs = useAsync(listTechnicians, [], undefined, { cache: 'technicians' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [asking, setAsking] = useState<{ id: number; kind: 'remove' | 'move' } | null>(null)
  const [reason, setReason] = useState('')
  const [robotId, setRobotId] = useState('')
  const [techId, setTechId] = useState('')
  const [slot, setSlot] = useState('')

  const close = () => {
    setAsking(null)
    setReason('')
    setRobotId('')
    setTechId('')
    setSlot('')
  }
  const run = async (job: JobFn) => {
    setBusy(true)
    setErr('')
    try {
      await job()
      close()
      onChanged()
    } catch (e) {
      setErr(orderErrorKey(e))
    } finally {
      setBusy(false)
    }
  }
  const when = (iso: string) => new Date(iso).toLocaleString(locale, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

  return (
    <>
      {err && <p className="lg-error" role="alert">{errText(t, err)}</p>}
      <ul className="wk-jobs">
        {jobs.map((j) => (
          <li key={j.id} className="wk-job">
            <span className="wk-job-main">
              <span>
                <b>{j.orderCode}</b> · {j.robotCode || t('tw.noRobot')} · {j.technicianName}{j.isRewrite ? ` · ${t('wk.rewrite')}` : ''}
                <br />
                <span className="sd-sub">{when(j.slotStart)} → {when(j.slotEnd)} · {t(`js.${j.status}`)}</span>
                {(j.slotState === 'LATE' || j.slotState === 'MISSED' || j.slotState === 'OVERRUN') && (
                  <><br /><span className={`chip ${j.slotState === 'MISSED' ? 'bad' : 'warn'}`}>{t(`wk.slot.${j.slotState}`, { when: when(j.expectedEnd) })}</span></>
                )}
                {j.startReason && <><br /><span className="sd-sub">{t('wk.slot.offSchedule', { reason: j.startReason })}</span></>}
              </span>
              {j.status === 'SCHEDULED' && !asking && (
                <span className="wk-inline">
                  <button className="vh-link" onClick={() => setAsking({ id: j.id, kind: 'move' })}>{t('wk.move')}</button>
                  <button className="vh-link" onClick={() => setAsking({ id: j.id, kind: 'remove' })}>{t('wk.unschedule')}</button>
                </span>
              )}
            </span>
            {asking?.id === j.id && (
              <div className="wk-form">
                {asking.kind === 'move' && (
                  <>
                    <label className="vh-label">
                      {t('wk.technician')}
                      <select className="vh-select" value={techId} onChange={(e) => { setTechId(e.target.value); setRobotId('') }}>
                        <option value="">{t('wk.keep')}</option>
                        {(techs.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.fullName} · {x.robots.map((r) => r.code).join(', ') || t('wk.cal.noRobotShort')}</option>)}
                      </select>
                    </label>
                    <label className="vh-label">
                      {t('wk.robot')}
                      <select className="vh-select" value={robotId} onChange={(e) => setRobotId(e.target.value)}>
                        {/* Another technician: the old robot is dropped unless it is theirs too (the backend decides). */}
                        <option value="">{t(techId && Number(techId) !== j.technicianId ? 'wk.cal.techPicks' : 'wk.keep')}</option>
                        {((techs.data ?? []).find((x) => x.id === (techId ? Number(techId) : j.technicianId))?.robots ?? []).map((r) =>
                          <option key={r.id} value={r.id} disabled={r.status === 'MAINTENANCE' || r.status === 'BROKEN'}>{r.code} · {t(`rs.${r.status}`)}</option>)}
                      </select>
                    </label>
                    <label className="vh-label">
                      {t('wk.slot')}
                      <input className="vh-input" type="datetime-local" value={slot} onChange={(e) => setSlot(e.target.value)} />
                    </label>
                  </>
                )}
                <label className="vh-label wk-grow">
                  {t('wk.unscheduleReason')}
                  <input className="vh-input" value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
                </label>
                <ReasonPicks keys={['mgr.reason.unsched1', 'mgr.reason.unsched2', 'mgr.reason.unsched3']} onPick={setReason} />
                <button className="vh-btn vh-btn--ghost vh-btn--sm" onClick={close}>{t('ov.back')}</button>
                <button
                  className="vh-btn vh-btn--primary vh-btn--sm"
                  disabled={busy || !reason.trim() || (asking.kind === 'move' && !robotId && !techId && !slot)}
                  onClick={() => void run(() => (asking.kind === 'remove'
                    ? unscheduleJob(j.id, reason.trim())
                    : rescheduleJob(j.id, {
                      ...(robotId ? { robot_id: Number(robotId) } : {}),
                      ...(techId ? { technician_id: Number(techId) } : {}),
                      ...(slot ? { slot_start: new Date(slot).toISOString() } : {}),
                      reason: reason.trim(),
                    })))}
                >
                  {t(asking.kind === 'remove' ? 'wk.unschedule' : 'wk.move')}
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </>
  )
}

function OrderJobs({ id, version, onChanged }: { id: number; version: number; onChanged: () => void }) {
  const t = useT()
  const jobs = useAsync(() => orderJobs(id), [id, version])
  const active = (jobs.data ?? []).filter((j) => !['CANCELLED', 'DONE'].includes(j.status))
  return (
    <>
      {!!active.length && (
        <section className="wk-block">
          <h3>{t('wk.jobs')}</h3>
          <JobList jobs={active} onChanged={onChanged} />
        </section>
      )}
    </>
  )
}
