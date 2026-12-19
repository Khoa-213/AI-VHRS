import { API_BASE, getTokens, refreshTokens } from './api'

/**
 * Live pen force of a robot (`BE/docs/FE_API_GUIDE.md` 7z-26). The Robot Agent relays the Hall signal to the backend, the
 * backend turns it into newtons with the robot's active calibration, and this follows it over a WebSocket.
 *
 * Display only: nothing here can stop or start a robot. A force that is not known is `null` with a reason in `state`;
 * it is never 0.
 */

export type ForceState =
  | 'NORMAL' | 'LOW_FORCE' | 'HIGH_FORCE' | 'CRITICAL_FORCE' | 'NO_CONTACT' | 'MEASURED'
  | 'CALIBRATION_REQUIRED' | 'CALIBRATION_MISMATCH' | 'SIMULATED' | 'SENSOR_INVALID' | 'SENSOR_SATURATED'
  | 'SENSOR_STALE' | 'OFFLINE' | 'THRESHOLD_WATCH'

const STATES: readonly string[] = ['NORMAL', 'LOW_FORCE', 'HIGH_FORCE', 'CRITICAL_FORCE', 'NO_CONTACT', 'MEASURED', 'CALIBRATION_REQUIRED',
  'CALIBRATION_MISMATCH', 'SIMULATED', 'SENSOR_INVALID', 'SENSOR_SATURATED', 'SENSOR_STALE', 'OFFLINE', 'THRESHOLD_WATCH']
/** A state the backend may add later is shown as "sensor data not usable" rather than as a raw code. */
const toState = (s: unknown): ForceState => (STATES.includes(String(s)) ? (s as ForceState) : 'SENSOR_INVALID')

export interface ForceSample { t: number; seq: number; signal: number | null; forceN: number | null; state: ForceState; phase: string | null }
export interface ForceLimits { min: number; target: number; max: number; hard: number }
export interface ForceStatus {
  robotId: number
  connected: boolean
  fresh: boolean
  state: ForceState
  deviceId: string | null
  firmware: string | null
  simulated: boolean
  /** THRESHOLD_ONLY: the workstation watches a warning and a stop level of the raw signal and measures no force. */
  calibration: 'VALID' | 'CALIBRATION_REQUIRED' | 'CALIBRATION_MISMATCH' | 'SIMULATED' | 'THRESHOLD_ONLY'
  calibrationVersion: string | null
  maxForceN: number | null
  limits: ForceLimits | null
  latest: ForceSample | null
}

type RawRow = [number, number, number | null, number | null, string, string | null]
interface RawStatus {
  robot_id: number; connected: boolean; fresh: boolean; state: string; device_id: string | null; firmware: string | null
  simulated: boolean; calibration: ForceStatus['calibration']; calibration_version: string | null; max_force_n: number | null
  limits: { f_min_n: number; f_target_n: number; f_max_n: number; f_hard_n: number } | null
  latest: { t: number; seq: number; signal: number | null; force_n: number | null; state: string; phase: string | null } | null
  series?: RawRow[]
}

const toSample = (r: RawRow): ForceSample => ({ t: r[0], seq: r[1], signal: r[2], forceN: r[3], state: toState(r[4]), phase: r[5] })

const toStatus = (s: RawStatus): ForceStatus => ({
  robotId: s.robot_id, connected: s.connected, fresh: s.fresh, state: toState(s.state), deviceId: s.device_id, firmware: s.firmware,
  simulated: s.simulated, calibration: s.calibration, calibrationVersion: s.calibration_version, maxForceN: s.max_force_n,
  limits: s.limits && { min: s.limits.f_min_n, target: s.limits.f_target_n, max: s.limits.f_max_n, hard: s.limits.f_hard_n },
  latest: s.latest && { t: s.latest.t, seq: s.latest.seq, signal: s.latest.signal, forceN: s.latest.force_n, state: toState(s.latest.state), phase: s.latest.phase },
})

/** `wss://host/api/v1/...` from the same base the REST calls use (absolute in production, the page's own origin in dev). */
export function forceStreamUrl(robotId: number, base: string = API_BASE, origin: string = window.location.origin): string {
  const http = /^https?:\/\//.test(base) ? base : origin + base
  return `${http.replace(/^http/, 'ws')}/manager/robots/${robotId}/force/stream`
}

export const KEEP_SECONDS = 60

/** Adds new samples and keeps the last minute. A sequence that starts again (device or agent restart) is a new picture. */
export function mergeSamples(old: ForceSample[], fresh: ForceSample[]): ForceSample[] {
  if (!fresh.length) return old
  const all = [...old.filter((p) => p.t < fresh[0].t), ...fresh]
  const from = all[all.length - 1].t - KEEP_SECONDS
  return all.filter((p) => p.t >= from)
}

export const GAP_SECONDS = 0.5          // the agent sends about 20 samples a second: half a second without one is a gap

/** Runs of samples that may be joined by a line: broken at a time gap and wherever the value is not known. */
export function segments(points: ForceSample[], value: (p: ForceSample) => number | null): ForceSample[][] {
  const out: ForceSample[][] = []
  let cur: ForceSample[] = []
  let prev: ForceSample | null = null
  for (const p of points) {
    const v = value(p)
    if (v === null || (prev && p.t - prev.t > GAP_SECONDS)) {
      if (cur.length) out.push(cur)
      cur = []
    }
    if (v !== null) cur.push(p)
    prev = p
  }
  if (cur.length) out.push(cur)
  return out
}

export type Link = 'connecting' | 'open' | 'closed' | 'denied'
export interface ForceFeed { status: ForceStatus | null; samples: ForceSample[]; link: Link }

/**
 * Follows one robot until `stop()` is called. The first message is the login (a browser WebSocket has no Authorization
 * header and a token in the URL would be logged). Reconnects after 3 s; when the login is refused it refreshes the token
 * once before trying again, and gives up (`denied`) when the account may not watch this robot.
 */
export function followForce(robotId: number, onChange: (feed: ForceFeed) => void, make: (url: string) => WebSocket = (u) => new WebSocket(u)): () => void {
  let feed: ForceFeed = { status: null, samples: [], link: 'connecting' }
  let ws: WebSocket | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let stopped = false
  let refreshed = false
  const set = (patch: Partial<ForceFeed>) => { feed = { ...feed, ...patch }; if (!stopped) onChange(feed) }

  const open = () => {
    if (stopped) return
    const token = getTokens()?.access
    if (!token) { set({ link: 'denied' }); return }
    set({ link: 'connecting' })
    ws = make(forceStreamUrl(robotId))
    ws.onopen = () => ws?.send(JSON.stringify({ type: 'auth', token }))
    ws.onmessage = (e) => {
      let m: { type?: string; items?: RawRow[]; status?: RawStatus } & Partial<RawStatus>
      try { m = JSON.parse(String(e.data)) } catch { return }
      if (m.type === 'snapshot') {
        refreshed = false
        set({ link: 'open', status: toStatus(m as RawStatus), samples: (m.series ?? []).map(toSample) })
      } else if (m.type === 'samples' && m.items) {
        const fresh = m.items.map(toSample)
        const last = fresh[fresh.length - 1]
        set({ samples: mergeSamples(feed.samples, fresh), status: feed.status && last ? { ...feed.status, connected: true, fresh: true, state: last.state, latest: last } : feed.status })
      } else if (m.type === 'status' && m.status) {
        set({ status: toStatus(m.status) })
      }
    }
    ws.onclose = (e) => {
      if (stopped) return
      if (e.code === 4403) { set({ link: 'denied' }); return }
      set({ link: 'closed', status: feed.status && { ...feed.status, fresh: false } })
      const again = () => { timer = setTimeout(open, 3000) }
      if (e.code === 4401 && !refreshed) { refreshed = true; void refreshTokens().then((ok) => (ok ? open() : set({ link: 'denied' }))) } else again()
    }
  }
  open()
  return () => {
    stopped = true
    clearTimeout(timer)
    ws?.close()
  }
}
