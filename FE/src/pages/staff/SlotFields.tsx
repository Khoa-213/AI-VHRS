import type { ReactNode } from 'react'
import { useLocale, useT } from '../../i18n'
import { Link } from '../../router/router'
import type { Job, ScheduleConfig, Technician, TechnicianRobot } from '../../services/workshop'
import { at, clockOf, dateKey, hm, robotState, usableRobots, type SlotRulesFor, type Verdict } from './scheduleMath'

/** One of the technician's robots, or null: the technician picks it before preparing. */
export interface SlotDraft {
  techId: number
  robotId: number | null
  date: string
  time: string
}

export const draftAt = (c: ScheduleConfig, d: SlotDraft) => at(c, d.date, hm(d.time))

/** Dates and refusals of the schedule, in the workshop's clock whatever the browser's. */
export function useSlotWords(c: ScheduleConfig) {
  const t = useT()
  const locale = useLocale()
  const dayName = (key: string, opts: Intl.DateTimeFormatOptions) => new Date(`${key}T00:00:00Z`).toLocaleDateString(locale, { timeZone: 'UTC', ...opts })
  const shortDate = (key: string) => dayName(key, { day: '2-digit', month: '2-digit' })
  const longDay = (key: string) => dayName(key, { weekday: 'short', day: '2-digit', month: '2-digit' })
  const moment = (ms: number) => `${longDay(dateKey(c, ms))}, ${clockOf(c, ms)}`
  const verdictText = (v: Verdict, name: string) => {
    switch (v.kind) {
      case 'noRobot': return t('wk.cal.noOwnRobot')
      case 'noFit': return t('wk.cal.noFit', { name })
      case 'robot': return t('wk.cal.robotOff', { status: t(`rs.${v.status}`) })
      case 'robotNoFit': return t('err.robotNotSuitable')
      case 'closed': return t('wk.cal.closed', { start: c.workingHours.start, end: c.workingHours.end })
      case 'past': return t('wk.cal.past')
      case 'soon': return t('wk.cal.soon', { n: v.minutes })
      case 'robotBusy': return t('wk.cal.robotBusy', { code: v.code })
      case 'allRobotsBusy': return t('wk.cal.allRobotsBusy', { name })
      case 'techBusy': return t('wk.cal.techBusy', { code: v.code })
      default: return ''
    }
  }
  return { dayName, shortDate, longDay, moment, verdictText }
}

/** Technician, date, start and robot, for booking a job and for moving one. Each robot says whether it can take the job at
 *  the time chosen: free, busy with which order and until when, or not for this pen; only a free one can be picked. */
export default function SlotFields({ config: c, techs, draft, onChange, minutes, jobs, rules, keepRobot, children }: {
  config: ScheduleConfig
  techs: Technician[]
  draft: SlotDraft
  onChange: (d: SlotDraft) => void
  minutes: number
  jobs: Job[]
  rules: SlotRulesFor
  /** The backend keeps this robot when none is sent, so "let the technician choose" is not offered beside it. */
  keepRobot?: number | null
  children?: ReactNode
}) {
  const t = useT()
  const { shortDate } = useSlotWords(c)
  const tech = techs.find((x) => x.id === draft.techId)
  const start = draftAt(c, draft)
  const now = Date.now()
  const robotLabel = (r: TechnicianRobot) => {
    const s = robotState(c, r, start, minutes, jobs, now, rules)
    if (s.kind === 'free') return { text: t('wk.rob.free', { code: r.code }), off: false }
    if (s.kind === 'busy') {
      const day = dateKey(c, s.until)
      const when = day === draft.date ? clockOf(c, s.until) : `${clockOf(c, s.until)} ${shortDate(day)}`
      return { text: t('wk.rob.busy', { code: r.code, order: s.code, when }), off: true }
    }
    if (s.kind === 'noFit') return { text: t('wk.rob.noFit', { code: r.code }), off: true }
    return { text: `${r.code} · ${t(`rs.${r.status}`)}`, off: s.kind === 'off' }
  }
  const inService = (x: Technician) => usableRobots(x, undefined).length > 0
  return (
    <>
      <div className="wc-fields">
        <label className="vh-label">
          {t('wk.technician')}
          <select className="vh-select" name="tech" value={draft.techId} onChange={(e) => onChange({ ...draft, techId: Number(e.target.value), robotId: null })}>
            {techs.map((x) => (
              <option key={x.id} value={x.id} disabled={!inService(x)}>{x.fullName} · {x.robots.map((r) => r.code).join(', ') || t('wk.cal.noRobotShort')}</option>
            ))}
          </select>
        </label>
        <label className="vh-label">
          {t('wk.cal.date')}
          <input className="vh-input" type="date" value={draft.date} onChange={(e) => e.target.value && onChange({ ...draft, date: e.target.value })} />
        </label>
        <label className="vh-label">
          {t('wk.slot')}
          <input className="vh-input" type="time" step={c.slotStepMin * 60} value={draft.time} onChange={(e) => e.target.value && onChange({ ...draft, time: e.target.value })} />
        </label>
        <label className="vh-label">
          {t('wk.robot')}
          <select className="vh-select" name="robot" value={draft.robotId ?? ''} onChange={(e) => onChange({ ...draft, robotId: e.target.value ? Number(e.target.value) : null })}>
            {(keepRobot == null || draft.robotId === null) && <option value="">{t('wk.cal.techPicks')}</option>}
            {(tech?.robots ?? []).map((r) => {
              const l = robotLabel(r)
              return <option key={r.id} value={r.id} disabled={l.off}>{l.text}</option>
            })}
          </select>
        </label>
      </div>
      {tech && !inService(tech) && <p className="wk-warn">{t('wk.cal.techNoRobot', { name: tech.fullName })} <Link to="/staff/robots">{t('wk.cal.toRobots')}</Link></p>}
      {children}
    </>
  )
}
