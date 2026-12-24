import type { Job, ScheduleConfig, Technician, TechnicianRobot } from '../../services/workshop'

/** Calendar maths for the schedule page, in the workshop's clock from `GET /manager/schedule/config`. Mirrors `BE/app/domain/scheduling_rules.py`; the backend still decides on booking. */

const MINUTE = 60_000
const DAY_MS = 86_400_000
/** A suggestion stays bookable this long after it was shown (`LEAD_GRACE_MIN` in the backend). */
const LEAD_GRACE_MIN = 15

export const hm = (v: string) => {
  const [h, m] = v.split(':').map(Number)
  return h * 60 + m
}

const offsetMs = (c: ScheduleConfig) => c.workingHours.utcOffsetMin * MINUTE
const keyMs = (key: string) => Date.parse(`${key}T00:00:00Z`)

export const dateKey = (c: ScheduleConfig, ms: number) => new Date(ms + offsetMs(c)).toISOString().slice(0, 10)
export const clockOf = (c: ScheduleConfig, ms: number) => new Date(ms + offsetMs(c)).toISOString().slice(11, 16)
export const addDays = (key: string, n: number) => new Date(keyMs(key) + n * DAY_MS).toISOString().slice(0, 10)
export const daysBetween = (a: string, b: string) => Math.round((keyMs(b) - keyMs(a)) / DAY_MS)
export const at = (c: ScheduleConfig, key: string, minutes: number) => keyMs(key) + minutes * MINUTE - offsetMs(c)

const weekday = (key: string) => new Date(keyMs(key)).getUTCDay() || 7
export const isWorkingDay = (c: ScheduleConfig, key: string) => c.workingHours.days.includes(weekday(key))
const openMs = (c: ScheduleConfig, key: string) => at(c, key, hm(c.workingHours.start))
const closeMs = (c: ScheduleConfig, key: string) => at(c, key, hm(c.workingHours.end))

export const dayMinutes = (c: ScheduleConfig) => hm(c.workingHours.end) - hm(c.workingHours.start)
export const isOpen = (c: ScheduleConfig, ms: number) => {
  const key = dateKey(c, ms)
  return isWorkingDay(c, key) && ms >= openMs(c, key) && ms < closeMs(c, key)
}

/** Working days of the week holding `key`, Monday first. */
export const weekDays = (c: ScheduleConfig, key: string) => {
  const monday = addDays(key, 1 - weekday(key))
  return [0, 1, 2, 3, 4, 5, 6].map((i) => addDays(monday, i)).filter((d) => isWorkingDay(c, d))
}

/** The nearest working day from `key`, walking `step` days at a time. */
export const workingDayFrom = (c: ScheduleConfig, key: string, step: 1 | -1) => {
  let d = key
  for (let i = 0; i < 15 && !isWorkingDay(c, d); i++) d = addDays(d, step)
  return d
}

/** End of `minutes` of work begun at `start`, stretched over the following working days (`add_working_minutes`). */
export function addWorkingMinutes(c: ScheduleConfig, start: number, minutes: number) {
  let cur = start
  let left = minutes
  for (let guard = 0; guard < 1000; guard++) {
    const close = closeMs(c, dateKey(c, cur))
    const room = (close - cur) / MINUTE
    if (left <= room) return cur + left * MINUTE
    left -= room
    const next = workingDayFrom(c, addDays(dateKey(c, cur), 1), 1)
    cur = openMs(c, next)
  }
  return cur
}

/** The part of [start, end) inside a day's working hours, in minutes after opening. */
export function inDay(c: ScheduleConfig, start: number, end: number, key: string) {
  const a = Math.max(start, openMs(c, key))
  const b = Math.min(end, closeMs(c, key))
  return a < b ? { from: (a - openMs(c, key)) / MINUTE, minutes: (b - a) / MINUTE } : null
}

export type Verdict =
  | { kind: 'ok' }
  | { kind: 'noRobot' }
  | { kind: 'noFit' }
  | { kind: 'robotNoFit' }
  | { kind: 'robot'; status: string }
  | { kind: 'closed' }
  | { kind: 'past' }
  | { kind: 'soon'; minutes: number }
  | { kind: 'robotBusy'; code: string }
  | { kind: 'allRobotsBusy' }
  | { kind: 'techBusy'; code: string }

/** What a check needs to know about the job itself. */
export interface SlotRulesFor {
  /** Pen category of the order; undefined when not known, and then no robot is refused for it. */
  pen?: string | null
  /** The job being moved: it does not clash with itself. */
  exceptJobId?: number
  /** Moved without changing its time: the lead time does not apply. */
  keepsTime?: boolean
}

/** As `_robot_fits` in the backend: no list means any pen. */
const fits = (r: TechnicianRobot, pen: string | null | undefined) => pen === undefined || !r.pens?.length || (pen !== null && r.pens.includes(pen))
export const usableRobots = (tech: Technician, pen: string | null | undefined) => tech.robots.filter((r) => r.status === 'AVAILABLE' && fits(r, pen))

/** Jobs holding their robot and technician in [start, end). One that runs over holds them until `expectedEnd`, not until its slot ends. */
const holding = (jobs: Job[], start: number, end: number, now: number, exceptJobId?: number) => jobs.filter((j) =>
  j.id !== exceptJobId && Date.parse(j.expectedEnd) > now && Date.parse(j.slotStart) < end && start < Date.parse(j.expectedEnd))

/** `idle`: in service, but the time chosen is outside working hours, so free or busy says nothing. */
export type RobotState = { kind: 'free' } | { kind: 'idle' } | { kind: 'off' } | { kind: 'noFit' } | { kind: 'busy'; code: string; until: number }

export function robotState(c: ScheduleConfig, r: TechnicianRobot, start: number, minutes: number, jobs: Job[], now: number, rules: SlotRulesFor): RobotState {
  if (r.status !== 'AVAILABLE') return { kind: 'off' }
  if (!fits(r, rules.pen)) return { kind: 'noFit' }
  if (!isOpen(c, start)) return { kind: 'idle' }
  const mine = holding(jobs, start, addWorkingMinutes(c, start, minutes), now, rules.exceptJobId).filter((j) => j.robotId === r.id)
  if (!mine.length) return { kind: 'free' }
  const last = mine.reduce((a, b) => (Date.parse(b.expectedEnd) > Date.parse(a.expectedEnd) ? b : a))
  return { kind: 'busy', code: last.orderCode, until: Date.parse(last.expectedEnd) }
}

/**
 * Can this technician take the job at `start` (migration 0032)? With `robotId` the chosen robot (one of theirs) must be in service,
 * take the order's pen and be free; without it at least one such robot must be free, and the technician picks it later.
 */
export function checkSlot(c: ScheduleConfig, tech: Technician, robotId: number | null, start: number, minutes: number, jobs: Job[], now: number, rules: SlotRulesFor = {}): Verdict {
  if (!usableRobots(tech, undefined).length) return { kind: 'noRobot' }
  const usable = usableRobots(tech, rules.pen)
  if (!usable.length) return { kind: 'noFit' }
  const robot = robotId === null ? null : tech.robots.find((r) => r.id === robotId)
  if (robot && robot.status !== 'AVAILABLE') return { kind: 'robot', status: robot.status }
  if (robot && !fits(robot, rules.pen)) return { kind: 'robotNoFit' }
  if (!isOpen(c, start)) return { kind: 'closed' }
  if (start < now - MINUTE) return { kind: 'past' }
  if (!rules.keepsTime && start < now + (c.leadMin - LEAD_GRACE_MIN) * MINUTE) return { kind: 'soon', minutes: c.leadMin }
  const live = holding(jobs, start, addWorkingMinutes(c, start, minutes), now, rules.exceptJobId)
  const techClash = live.find((j) => j.technicianId === tech.id)
  if (techClash) return { kind: 'techBusy', code: techClash.orderCode }
  if (robot) {
    const robotClash = live.find((j) => j.robotId === robot.id)
    if (robotClash) return { kind: 'robotBusy', code: robotClash.orderCode }
  } else if (usable.every((r) => live.some((j) => j.robotId === r.id))) return { kind: 'allRobotsBusy' }
  return { kind: 'ok' }
}

/** The first time in the next three weeks this technician (and robot) can take the job, or null. */
export function firstFree(c: ScheduleConfig, tech: Technician, robotId: number | null, minutes: number, jobs: Job[], now: number, rules: SlotRulesFor): number | null {
  const earliest = now + c.leadMin * MINUTE
  for (let i = 0, day = dateKey(c, now); i < 21; i++, day = addDays(day, 1)) {
    if (!isWorkingDay(c, day)) continue
    for (let ms = openMs(c, day); ms < closeMs(c, day); ms += c.slotStepMin * MINUTE) {
      if (ms >= earliest && checkSlot(c, tech, robotId, ms, minutes, jobs, now, rules).kind === 'ok') return ms
    }
  }
  return null
}

export type Deadline =
  | { state: 'none' }
  | { state: 'overdue' | 'tight'; eta: string; safe: string }
  | { state: 'normal'; eta: string; safe: string; lastOk: string }

/** `eta` is a date. As in `eta_risk`, a job is late when its finish date plus `eta_buffer_days` passes it. */
export function deadlineOf(c: ScheduleConfig, eta: string | null, now: number): Deadline {
  if (!eta) return { state: 'none' }
  const today = dateKey(c, now)
  const safe = addDays(eta, -c.etaBufferDays)
  if (eta < today) return { state: 'overdue', eta, safe }
  if (safe < today) return { state: 'tight', eta, safe }
  const lastOk = workingDayFrom(c, safe, -1)
  return lastOk < today ? { state: 'tight', eta, safe } : { state: 'normal', eta, safe, lastOk }
}

export const lateDays = (c: ScheduleConfig, d: Deadline, end: number) =>
  d.state === 'none' ? 0 : Math.max(0, daysBetween(d.safe, dateKey(c, end)))
