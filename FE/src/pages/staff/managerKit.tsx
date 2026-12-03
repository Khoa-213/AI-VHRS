import { CheckCircle, Info, PauseCircle, PencilLine, Warning, WarningOctagon, WifiSlash } from '@phosphor-icons/react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { useT } from '../../i18n'
import type { RobotStatus } from '../../services/robot'

/**
 * Building blocks of the Manager screens in the Staff frame (`staff-ui.css`, `staff-theme.css`, `manager-ui.css`): panels,
 * workshop chips, the Staff period switch and the Staff area chart with its data table. Colours come from theme tokens only.
 */

/** Workshop chip tones (`ws.css`, re-coloured for dark mode by `staff-theme.css`), plus `navy` for the Staff accent. */
export type Tone = 'good' | 'warn' | 'bad' | 'info' | 'mute' | 'navy'

/** A panel with a heading, an optional one-line explanation and something on the right. */
export function Panel({ title, sub, aside, children, className }: { title: string; sub?: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  const id = useId()
  return (
    <section className={`panel${className ? ` ${className}` : ''}`} aria-labelledby={id}>
      <div className="ph">
        <div className="mgr-ph-text"><h2 id={id}>{title}</h2>{sub && <p className="sub">{sub}</p>}</div>
        {aside}
      </div>
      {children}
    </section>
  )
}

/** A chip; with an icon the icon replaces the dot, so state is never colour alone. */
export function Chip({ tone = 'mute', icon, children }: { tone?: Tone; icon?: ReactNode; children: ReactNode }) {
  return <span className={`chip mgr-chip ${tone}${icon ? ' ico' : ''}`}>{icon}{children}</span>
}

const STATE_TONE: Record<RobotStatus['state'], Tone> = {
  OFFLINE: 'mute', IDLE: 'good', PREPARING: 'info', WRITING: 'navy', PAUSED_SAFE: 'warn', DANGER: 'bad',
}

/** Robot state with an icon and the word. */
export function StateChip({ state }: { state: RobotStatus['state'] }) {
  const t = useT()
  const icon = state === 'DANGER' ? <WarningOctagon size={14} weight="fill" aria-hidden />
    : state === 'OFFLINE' ? <WifiSlash size={14} aria-hidden />
      : state === 'PAUSED_SAFE' ? <PauseCircle size={14} aria-hidden />
        : state === 'WRITING' ? <PencilLine size={14} aria-hidden />
          : <CheckCircle size={14} aria-hidden />
  return <Chip tone={STATE_TONE[state]} icon={icon}>{t(`rb.state.${state}`)}</Chip>
}

const LEVEL_TONE: Tone[] = ['mute', 'mute', 'info', 'warn', 'bad']

/** Alert level 1 to 4 with an icon and the word. Level 4 is red: press the physical E-Stop. */
export function LevelChip({ level }: { level: number }) {
  const t = useT()
  const n = Math.min(4, Math.max(1, Math.round(level)))
  const icon = n >= 4 ? <WarningOctagon size={14} weight="fill" aria-hidden /> : n >= 2 ? <Warning size={14} aria-hidden /> : <Info size={14} aria-hidden />
  return <Chip tone={LEVEL_TONE[n]} icon={icon}>{t(`mgr.level.${n}`)}</Chip>
}

/** The Staff period switch (`.staff-period`). */
export function Period<T extends string | number | boolean>({ options, value, onChange, label, text }: {
  options: readonly T[]; value: T; onChange: (v: T) => void; label: string; text: (v: T) => string
}) {
  return (
    <div className="staff-period" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={String(o)} type="button" className={value === o ? 'on' : ''} aria-pressed={value === o} onClick={() => onChange(o)}>{text(o)}</button>
      ))}
    </div>
  )
}

export interface Point { label: string; long: string; value: number; readout: string }

/** A round top for the value axis: 2 × (1, 2 or 5 × 10^k), never below 2 so counts get whole-number ticks. */
function niceTop(v: number) {
  const half = Math.max(1, v / 2)
  const mag = 10 ** Math.floor(Math.log10(half))
  return 2 * ([1, 2, 5, 10].find((m) => m * mag >= half) ?? 10) * mag
}

/**
 * The Manager's area chart (owner 2026-12-03, option B of the preview: smooth line over a fading gradient, a crosshair and a
 * value bubble on hover). It is drawn at the box's real pixel size, so labels stay 11px at every width, and it grows to the
 * height its panel gives it. Each day is a focusable band that shows its value; `Show table` opens the same numbers, so the
 * chart is never the only way to read them.
 */
export function LineChart({ points, caption, column, locale }: { points: Point[]; caption: string; column: string; locale: string }) {
  const t = useT()
  const [hi, setHi] = useState<number | null>(null)
  const [box, setBox] = useState({ w: 0, h: 0 })
  const fig = useRef<HTMLDivElement>(null)
  const grad = `mgr-area-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  useEffect(() => {
    const el = fig.current
    if (!el) return
    const ro = new ResizeObserver(() => setBox({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const n = points.length
  const { w: W, h: H } = box
  const max = Math.max(...points.map((p) => p.value), 0)
  const min = Math.min(...points.map((p) => p.value), 0)
  const top = niceTop(max)
  const bottom = min < 0 ? -niceTop(-min) : 0
  const ticks = bottom < 0 ? [top, 0, bottom] : [top, top / 2, 0]
  const tickText = (v: number) => v.toLocaleString(locale, { notation: 'compact', maximumFractionDigits: 1 })
  const L = 8 + Math.max(...ticks.map((v) => tickText(v).length)) * 7, R = 10, T = 12, B = 28
  const pw = Math.max(1, W - L - R), ph = Math.max(1, H - T - B)
  const x = (i: number) => (n === 1 ? L + pw / 2 : L + (i * pw) / (n - 1))
  const y = (v: number) => T + ph - ((v - bottom) / (top - bottom)) * ph
  // Control points level with each end: the curve is smooth and never dips past a value it passes through.
  const line = points.map((p, i) => {
    if (!i) return `M${x(0)},${y(p.value)}`
    const mx = (x(i) - x(i - 1)) / 2
    return `C${x(i - 1) + mx},${y(points[i - 1].value)} ${x(i) - mx},${y(p.value)} ${x(i)},${y(p.value)}`
  }).join('')
  const most = Math.max(2, Math.floor(pw / 64))
  const every = Math.max(1, Math.ceil(n / most))
  const shown = hi === null ? null : points[hi]
  const band = n > 1 ? pw / (n - 1) : pw

  return (
    <div className="mgr-chart">
      <p className="staff-sr" aria-live="polite">{shown ? `${shown.long}: ${shown.readout}` : ''}</p>
      <div className="mgr-chart-fig" ref={fig}>
        {W > 0 && (
          <svg width={W} height={H} role="group" aria-label={caption}>
            <defs>
              <linearGradient id={grad} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stopColor="var(--staff-series-2)" stopOpacity=".32" />
                <stop offset="1" stopColor="var(--staff-series-2)" stopOpacity="0" />
              </linearGradient>
            </defs>
            {ticks.map((v) => (
              <g key={v}>
                <path d={`M${L} ${y(v)}H${W - R}`} stroke="var(--line)" strokeDasharray={v === bottom ? undefined : '3 4'} />
                <text x={L - 8} y={y(v) + 4} textAnchor="end">{tickText(v)}</text>
              </g>
            ))}
            {n > 1 && <path d={`${line}L${x(n - 1)},${y(bottom)}L${x(0)},${y(bottom)}Z`} fill={`url(#${grad})`} />}
            {n > 1 && <path d={line} fill="none" stroke="var(--staff-series-2)" strokeWidth="2.25" strokeLinecap="round" />}
            {points.map((p, i) => ((n - 1 - i) % every === 0
              ? <text key={`l${i}`} x={x(i)} y={H - 8} textAnchor={n > 1 && i === 0 ? 'start' : n > 1 && i === n - 1 ? 'end' : 'middle'}>{p.label}</text>
              : null))}
            {shown && hi !== null && (
              <g className="mgr-chart-hi" aria-hidden>
                <path d={`M${x(hi)} ${T}V${y(bottom)}`} stroke="var(--ink3)" strokeDasharray="3 3" />
                <circle cx={x(hi)} cy={y(shown.value)} r="5" fill="var(--card)" stroke="var(--staff-series-2)" strokeWidth="2.5" />
              </g>
            )}
            {n === 1 && hi === null && <circle cx={x(0)} cy={y(points[0].value)} r="4" fill="var(--staff-series-2)" />}
            {points.map((p, i) => (
              <rect
                key={`h${i}`}
                className="mgr-chart-band"
                x={Math.max(L, x(i) - band / 2)} y={T}
                width={Math.min(x(i) + band / 2, W - R) - Math.max(L, x(i) - band / 2)} height={ph}
                fill="transparent"
                tabIndex={0}
                aria-label={`${p.long}: ${p.readout}`}
                onMouseEnter={() => setHi(i)} onMouseLeave={() => setHi(null)}
                onFocus={() => setHi(i)} onBlur={() => setHi(null)}
              />
            ))}
          </svg>
        )}
        {shown && hi !== null && W > 0 && (
          <div
            className="mgr-chart-tip"
            aria-hidden
            style={{ left: Math.min(Math.max(x(hi), 70), W - 70), top: y(shown.value) - 12 }}
          >
            <b>{shown.readout}</b><span>{shown.long}</span>
          </div>
        )}
      </div>
      <details className="staff-chart-data">
        <summary>{t('adm.viz.table')}</summary>
        <table>
          <caption className="staff-sr">{caption}</caption>
          <thead><tr><th scope="col">{t('mgr.rp.period')}</th><th scope="col">{column}</th></tr></thead>
          <tbody>{points.map((p, i) => <tr key={i}><th scope="row">{p.long}</th><td>{p.readout}</td></tr>)}</tbody>
        </table>
      </details>
    </div>
  )
}

/**
 * Ready reasons (owner 2026-11-30): one click fills the reason box with a common sentence, which can still be edited. The reason
 * stays required and stays the person's own: nothing is sent until they press the action's button.
 */
export function ReasonPicks({ keys, onPick, disabled }: { keys: string[]; onPick: (text: string) => void; disabled?: boolean }) {
  const t = useT()
  return (
    <div className="mgr-reasons" role="group" aria-label={t('mgr.reason.picks')}>
      <span className="sub">{t('mgr.reason.picks')}</span>
      {keys.map((key) => (
        <button key={key} type="button" className="mgr-reason" disabled={disabled} onClick={() => onPick(t(key as 'mgr.reason.picks'))}>
          {t(key as 'mgr.reason.picks')}
        </button>
      ))}
    </div>
  )
}
