import { useEffect, useState } from 'react'
import { useAsync } from '../../hooks/useAsync'
import { useT } from '../../i18n'
import type { Job as JobFn } from '../../services/async'
import { errText, orderErrorKey } from '../../services/orders'
import { calendarJobs, listTechnicians, rescheduleJob, scheduleConfig, type Job, type ScheduleConfig, type Technician } from '../../services/workshop'
import { addDays, addWorkingMinutes, at, checkSlot, clockOf, dateKey, firstFree } from './scheduleMath'
import SlotFields, { draftAt, useSlotWords, type SlotDraft } from './SlotFields'
import { ReasonPicks } from './managerKit'

const DAY = 86_400_000

interface Props { job: Job; busy: boolean; onClose: () => void; onMove: (send: JobFn) => void }

/** Moves a booked job to another time, technician or robot, with the same checks as the booking form (owner 2026-12-24):
 *  before, a clash was only told by the backend after pressing the button. */
export default function MoveJobForm(p: Props) {
  const t = useT()
  const config = useAsync(scheduleConfig, [])
  const techs = useAsync(listTechnicians, [], undefined, { cache: 'technicians' })
  const error = config.error ?? (techs.data ? null : techs.error)
  if (error) return <p className="lg-error" role="alert">{errText(t, orderErrorKey(error))}</p>
  if (!config.data || !techs.data) return <p className="sd-sub" role="status">{t('co.loading')}</p>
  return <Form {...p} config={config.data} techs={techs.data} />
}

function Form({ job, busy, onClose, onMove, config: c, techs }: Props & { config: ScheduleConfig; techs: Technician[] }) {
  const t = useT()
  const { moment, verdictText } = useSlotWords(c)
  const was = Date.parse(job.slotStart)
  const [reason, setReason] = useState('')
  const [now, setNow] = useState(() => Date.now())
  const [draft, setDraft] = useState<SlotDraft>(() => {
    const own = techs.find((x) => x.id === job.technicianId)?.robots.some((r) => r.id === job.robotId)
    return { techId: job.technicianId, robotId: own ? job.robotId : null, date: dateKey(c, was), time: clockOf(c, was) }
  })
  const [touched, setTouched] = useState(false)
  // From a week before (a job still running since then holds its robot) to three weeks after the day being looked at.
  const day = draft.date < dateKey(c, now) ? dateKey(c, now) : draft.date
  const jobsQ = useAsync(
    () => calendarJobs(new Date(Math.min(now, at(c, day, 0)) - 7 * DAY).toISOString(), new Date(at(c, addDays(day, 21), 0)).toISOString()),
    [day], 30000,
  )
  useEffect(() => {
    const h = window.setInterval(() => setNow(Date.now()), 30000)
    return () => window.clearInterval(h)
  }, [])

  const sameTime = draft.date === dateKey(c, was) && draft.time === clockOf(c, was)
  const start = sameTime ? was : draftAt(c, draft)
  const rules = { pen: job.penCategory, exceptJobId: job.id, keepsTime: sameTime }
  const tech = techs.find((x) => x.id === draft.techId)
  const jobs = jobsQ.data
  // A slot already behind us cannot be kept: open on the first free time instead of on an error.
  useEffect(() => {
    if (touched || !jobs || !tech || was >= Date.now()) return
    const free = firstFree(c, tech, draft.robotId, job.durationMin, jobs, Date.now(), { pen: job.penCategory, exceptJobId: job.id })
    if (free !== null) setDraft((d) => ({ ...d, date: dateKey(c, free), time: clockOf(c, free) }))
    setTouched(true)
  }, [touched, jobs, tech, was, c, draft.robotId, job.durationMin, job.penCategory, job.id])

  const check = tech && jobs ? checkSlot(c, tech, draft.robotId, start, job.durationMin, jobs, now, rules) : null
  const end = check && check.kind !== 'closed' ? addWorkingMinutes(c, start, job.durationMin) : null
  const changed = !sameTime || draft.techId !== job.technicianId || (draft.robotId !== null && draft.robotId !== job.robotId)

  return (
    <div className="wk-form wk-moveform">
      <SlotFields
        config={c} techs={techs} draft={draft} minutes={job.durationMin} jobs={jobs ?? []} rules={rules}
        keepRobot={draft.techId === job.technicianId ? job.robotId : null}
        onChange={(d) => { setTouched(true); setDraft(d) }}
      />
      {!!jobsQ.error && !jobs && <p className="lg-error" role="alert">{errText(t, orderErrorKey(jobsQ.error))}</p>}
      {end !== null && <p className="sd-sub">{t('wk.cal.endsAt', { when: moment(end) })}</p>}
      <p className={`wc-verdict ${check && check.kind !== 'ok' ? 'bad' : 'ok'}`} aria-live="polite" hidden={!check}>
        {check && (check.kind === 'ok' ? t('wk.cal.free') : verdictText(check, tech?.fullName ?? ''))}
      </p>
      <label className="vh-label wk-grow">
        {t('wk.unscheduleReason')}
        <input className="vh-input" value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
      </label>
      <ReasonPicks keys={['mgr.reason.unsched1', 'mgr.reason.unsched2', 'mgr.reason.unsched3']} onPick={setReason} />
      <div className="wc-actions">
        <button className="vh-btn vh-btn--ghost vh-btn--sm" onClick={onClose}>{t('ov.back')}</button>
        <button
          className="vh-btn vh-btn--primary vh-btn--sm"
          disabled={busy || !reason.trim() || !changed || check?.kind !== 'ok'}
          onClick={() => onMove(() => rescheduleJob(job.id, {
            ...(draft.robotId !== null && draft.robotId !== job.robotId ? { robot_id: draft.robotId } : {}),
            ...(draft.techId !== job.technicianId ? { technician_id: draft.techId } : {}),
            ...(sameTime ? {} : { slot_start: new Date(start).toISOString() }),
            reason: reason.trim(),
          }))}
        >
          {t('wk.move')}
        </button>
      </div>
    </div>
  )
}
