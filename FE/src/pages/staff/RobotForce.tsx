import { useEffect, useId, useRef, useState } from 'react'
import { useLocale, useT } from '../../i18n'
import { followForce, segments, type ForceFeed, type ForceSample, type ForceState, type ForceStatus } from '../../services/forceLive'
import { Chip, Panel, type Tone } from './managerKit'

const TONE: Record<ForceState, Tone> = {
  NORMAL: 'good', MEASURED: 'good', NO_CONTACT: 'info', LOW_FORCE: 'warn', HIGH_FORCE: 'warn', CRITICAL_FORCE: 'bad',
  CALIBRATION_REQUIRED: 'warn', CALIBRATION_MISMATCH: 'warn', SIMULATED: 'info', SENSOR_INVALID: 'bad', SENSOR_SATURATED: 'bad',
  SENSOR_STALE: 'mute', OFFLINE: 'mute', THRESHOLD_WATCH: 'info',
}
const WINDOW_S = 60
const H = 200

/**
 * The pen force of one robot as it is measured (Manager, `/staff/robots`). The workstation relays the gripper's Hall sensor to
 * the backend, which turns it into newtons with the robot's calibration; this panel only shows it. A force that is not known
 * (no calibration, another calibration at the workstation, a pretend sensor, a reading outside the calibrated range) is shown
 * as "not known" with the reason and the raw signal, never as 0 N. Nothing here commands the robot.
 */
export default function RobotForce({ robotId, robotCode }: { robotId: number; robotCode: string }) {
  const t = useT()
  const locale = useLocale()
  const [feed, setFeed] = useState<ForceFeed>({ status: null, samples: [], link: 'connecting' })
  // the page mounts one panel per robot (`key`), so a new robot starts from an empty picture
  useEffect(() => followForce(robotId, setFeed), [robotId])

  const s = feed.status
  const state: ForceState = feed.link === 'open' && s ? s.state : 'OFFLINE'
  const n2 = (v: number) => v.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const newton = (v: number | null | undefined) => (v === null || v === undefined ? t('mgr.fl.unknown') : t('mgr.fl.newton', { n: n2(v) }))
  const useForce = s?.calibration === 'VALID'
  const latest = s?.fresh ? s.latest : null

  return (
    <Panel
      title={t('mgr.fl.title', { code: robotCode })}
      sub={t('mgr.fl.sub')}
      aside={<span className="mgr-fl-chips">{s?.simulated && <Chip tone="info">{t('mgr.fl.simulated')}</Chip>}<Chip tone={TONE[state]}>{t(`mgr.fl.st.${state}`)}</Chip></span>}
    >
      {feed.link === 'denied' && <p className="lg-error" role="alert">{t('mgr.fl.denied')}</p>}
      {feed.link !== 'denied' && (!s || !s.connected) && <p className="sub" role="status">{t(feed.link === 'connecting' && !s ? 'co.loading' : 'mgr.fl.offline')}</p>}
      {s && s.connected && (
        <>
          <div className="mgr-health">
            <div><b>{useForce ? newton(latest?.forceN) : (latest?.signal ?? null) === null ? t('mgr.fl.unknown') : latest!.signal!.toLocaleString(locale, { minimumFractionDigits: 4, maximumFractionDigits: 4 })}</b><span>{t(useForce ? 'mgr.fl.now' : 'mgr.fl.signal')}</span></div>
            {s.limits && (
              <>
                <div><b>{newton(s.limits.target)}</b><span>{t('mgr.fl.target')}</span></div>
                <div><b>{t('mgr.fl.range', { a: n2(s.limits.min), b: n2(s.limits.max) })}</b><span>{t('mgr.fl.band')}</span></div>
                <div><b>{newton(s.limits.hard)}</b><span>{t('mgr.fl.hard')}</span></div>
              </>
            )}
          </div>
          <p className="sub mgr-fl-meta">{t('mgr.fl.meta', { device: s.deviceId ?? t('mgr.fl.unknown'), cal: s.calibrationVersion ?? t(`mgr.fl.cal.${s.calibration}`) })}</p>
          {!useForce && <p className="mgr-fl-note" role="status">{t(`mgr.fl.why.${s.calibration}`)}</p>}
          {!s.limits && <p className="sub">{t('mgr.fl.noJob')}</p>}
          <ForceChart samples={feed.samples} status={s} useForce={useForce} caption={t(useForce ? 'mgr.fl.chartForce' : 'mgr.fl.chartSignal')} />
        </>
      )}
      <p className="sub">{t('mgr.fl.displayOnly')}</p>
    </Panel>
  )
}

/**
 * The last minute. The line is broken wherever samples are missing or the value is not known, so a gap looks like a gap. With
 * a job running the writing band is shaded and the stop limit is a line. The same numbers are in the tiles above; the figure
 * carries a sentence with the latest value for screen readers.
 */
function ForceChart({ samples, status, useForce, caption }: { samples: ForceSample[]; status: ForceStatus; useForce: boolean; caption: string }) {
  const t = useT()
  const locale = useLocale()
  const box = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(0)
  const clip = `mgr-fl-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(el.clientWidth))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const value = (p: ForceSample) => (useForce ? p.forceN : p.signal)
  const runs = segments(samples, value)
  const all = runs.flat()
  const lim = useForce ? status.limits : null
  let lo = useForce ? 0 : Math.min(...all.map((p) => value(p)!))
  let hi = Math.max(...all.map((p) => value(p)!), lim?.hard ?? -Infinity)
  if (!all.length) { lo = 0; hi = 1 }
  if (hi - lo < 1e-6) hi = lo + (useForce ? 1 : 0.01)
  const pad = (hi - lo) * 0.08
  if (!useForce) lo -= pad
  hi += pad
  const t1 = samples.length ? samples[samples.length - 1].t : 0
  const x = (ts: number) => Math.max(0, Math.min(1, (ts - (t1 - WINDOW_S)) / WINDOW_S)) * w
  const y = (v: number) => H - ((v - lo) / (hi - lo)) * H
  const last = all[all.length - 1]
  const readout = last
    ? t(useForce ? 'mgr.fl.readForce' : 'mgr.fl.readSignal', { n: value(last)!.toLocaleString(locale, { maximumFractionDigits: useForce ? 2 : 4 }) })
    : t('mgr.fl.noData')

  return (
    <figure className="mgr-fl-chart">
      <figcaption>{caption}</figcaption>
      <div ref={box} className="mgr-fl-plot" role="img" aria-label={readout}>
        {w > 0 && (
          <svg width={w} height={H} aria-hidden>
            <clipPath id={clip}><rect width={w} height={H} /></clipPath>
            <g clipPath={`url(#${clip})`}>
              {lim && <rect className="band" x={0} width={w} y={y(lim.max)} height={Math.max(0, y(lim.min) - y(lim.max))} />}
              {lim && <line className="target" x1={0} x2={w} y1={y(lim.target)} y2={y(lim.target)} />}
              {lim && <line className="hard" x1={0} x2={w} y1={y(lim.hard)} y2={y(lim.hard)} />}
              {runs.map((run) => (run.length === 1
                ? <circle key={run[0].seq} className="dot" cx={x(run[0].t)} cy={y(value(run[0])!)} r={1.5} />
                : <polyline key={run[0].seq} className="trace" points={run.map((p) => `${x(p.t).toFixed(1)},${y(value(p)!).toFixed(1)}`).join(' ')} />))}
            </g>
          </svg>
        )}
        {!all.length && <p className="sub mgr-fl-empty">{t('mgr.fl.noData')}</p>}
      </div>
      {lim && (
        <ul className="mgr-fl-legend">
          <li className="band">{t('mgr.fl.legendBand')}</li>
          <li className="hard">{t('mgr.fl.legendHard')}</li>
        </ul>
      )}
    </figure>
  )
}
