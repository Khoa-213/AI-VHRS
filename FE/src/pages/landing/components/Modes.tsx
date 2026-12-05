import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { ORDER_HREF } from '../../../constants'
import Reveal from '../../../components/ui/Reveal'
import { useReveal } from '../../../hooks/useReveal'
import { useT } from '../../../i18n'
import '../modes.css'

/*
 * The slogan "You hand over your handwriting, the AI learns its strokes and writes what you feel" (owner 2026-12-04:
 * livelier, centred, the two ideas stressed in the hero ring's pink, violet and blue). The heading is two people editing
 * one line: the visitor's cursor sweeps the gradient over their part (`[[...]]` in `lp.modes.title`); the AI's cursor
 * runs a highlighter over its part (`{{...}}`), so the two ideas never look alike. Accents above and below the letters
 * (the tilde of "ữ", the dot of "ọ") stay whole: every painted layer reaches past the line box. The cards have the hero's round corners, tilt toward
 * the pointer and get the site's running border on hover; instead of an icon each one acts out its mode: the sample sheet
 * writes itself, a photo of handwriting is scanned and its strokes traced in ink, a pencil draws a line on a tablet.
 * The cards speak the slogan's language (owner 2026-12-04: they were plain and did not match it): each has one of its
 * colours (pink, violet, blue) as a drifting aura, a big gradient number and a link pill; a "you" flag like the heading's
 * cursor says what the visitor does, and the moving pens carry the same flags: AI writes the sample and reads the photo,
 * the visitor draws on the tablet.
 */

/** The flag on the typing cursor: "the AI learns its strokes" is the AI's part (owner 2026-12-04). */
const ROBOT = 'AI'
/** Sample customer content (AGENTS.md exceptions: stays Vietnamese). */
const SAMPLE = 'An khang thịnh vượng'

/** Cursive-looking scribble along a line, made of loops: not letters, only the look of a handwritten line. */
function scribble(x0: number, x1: number, y: number, seed: number): string {
  let d = `M${x0} ${y}`
  let x = x0
  let k = seed
  while (x < x1 - 6) {
    k = (k * 9301 + 49297) % 233280
    const r = k / 233280
    const w = 6 + r * 7
    const h = 5 + r * 9
    if (r > 0.62) d += ` c${(w * 0.2).toFixed(1)} ${(-h * 1.6).toFixed(1)} ${(w * 0.9).toFixed(1)} ${(-h * 1.5).toFixed(1)} ${(w * 0.35).toFixed(1)} 0 c${(-w * 0.3).toFixed(1)} ${(h * 0.6).toFixed(1)} ${(w * 0.4).toFixed(1)} ${(h * 0.5).toFixed(1)} ${(w * 0.65).toFixed(1)} 0`
    else d += ` c${(w * 0.3).toFixed(1)} ${(-h).toFixed(1)} ${(w * 0.7).toFixed(1)} ${(-h).toFixed(1)} ${(w * 0.5).toFixed(1)} 0 c${(-w * 0.1).toFixed(1)} ${(h * 0.7).toFixed(1)} ${(w * 0.4).toFixed(1)} ${(h * 0.6).toFixed(1)} ${(w * 0.5).toFixed(1)} 0`
    x += w
  }
  return d
}

const PHOTO_LINES = [scribble(22, 128, 62, 7), scribble(22, 118, 90, 31), scribble(22, 96, 118, 59)]
const SIGNATURE = 'M18 104 C30 70 46 44 56 60 C64 74 44 116 36 100 C28 84 72 52 88 66 C98 76 86 98 98 94 C110 90 114 64 128 72 C138 78 128 98 142 94 C156 90 160 70 176 76 C186 80 186 94 214 84'

function UploadArt() {
  // The scan is the AI reading the photo: its cursor rides the scan line, its ink is the highlighter's violet and blue.
  return (
    <span className="lp-art lp-art--photo" aria-hidden="true">
      <svg viewBox="0 0 150 170" width="150" height="170">
        <defs>
          <linearGradient id="lp-scan" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#fff" stopOpacity="0" />
            <stop offset=".85" stopColor="#fff" stopOpacity=".7" />
            <stop offset="1" style={{ stopColor: 'var(--g2)' }} />
          </linearGradient>
          <linearGradient id="lp-trace-g" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" style={{ stopColor: 'var(--g2)' }} />
            <stop offset="1" style={{ stopColor: 'var(--g3)' }} />
          </linearGradient>
        </defs>
        <rect x="4" y="4" width="142" height="162" rx="3" className="lp-photo-frame" />
        <rect x="12" y="12" width="126" height="128" className="lp-photo-paper" />
        {PHOTO_LINES.map((d) => <path key={d} d={d} className="lp-photo-raw" />)}
        {PHOTO_LINES.map((d, i) => <path key={i} d={d} pathLength={1} className="lp-photo-trace" style={{ animationDelay: `${0.5 + i * 0.35}s` }} />)}
        <rect x="12" y="12" width="126" height="16" className="lp-photo-scan" />
      </svg>
      <span className="lp-photo-flag"><b className="lp-flag lp-flag--ai">{ROBOT}</b></span>
    </span>
  )
}

function DrawArt({ you }: { you: string }) {
  // On the tablet it is the visitor who draws: the nib carries their flag, the stroke the slogan's pink and violet.
  return (
    <span className="lp-art lp-art--tablet" aria-hidden="true">
      <svg viewBox="0 0 232 150" width="232" height="150">
        <defs>
          <linearGradient id="lp-tab-g" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" style={{ stopColor: 'var(--g1)' }} />
            <stop offset="1" style={{ stopColor: 'var(--g2)' }} />
          </linearGradient>
        </defs>
        <rect x="2" y="2" width="228" height="146" rx="16" className="lp-tab-body" />
        <rect x="10" y="10" width="212" height="130" rx="9" className="lp-tab-screen" />
        <path d={SIGNATURE} pathLength={1} className="lp-tab-ink" />
      </svg>
      <span className="lp-tab-nib" style={{ offsetPath: `path('${SIGNATURE}')` } as CSSProperties}><b className="lp-flag lp-flag--you">{you}</b></span>
    </span>
  )
}

/** The heading: `[[...]]` is the visitor's selection, `{{...}}` what the robot types. */
function Title({ text, you }: { text: string; you: string }) {
  return (
    <>
      {text.split(/(\[\[.*?\]\]|\{\{.*?\}\})/).map((part, i) => {
        if (part.startsWith('[[')) {
          return (
            <span key={i} className="lp-mark lp-mark--you" data-text={part.slice(2, -2)}>
              <span className="lp-mark-text">{part.slice(2, -2)}</span>
              <span className="lp-caret" aria-hidden="true"><i>{you}</i></span>
            </span>
          )
        }
        if (part.startsWith('{{')) {
          const words = part.slice(2, -2)
          return (
            <span key={i} className="lp-mark lp-mark--bot" style={{ ['--n' as string]: Array.from(words).length }}>
              <span className="lp-mark-text">{words}</span>
              <span className="lp-caret" aria-hidden="true"><i>{ROBOT}</i></span>
            </span>
          )
        }
        return part
      })}
    </>
  )
}

const MODES = ['text', 'upload', 'draw'] as const

function ModeCard({ mode, lead, delay }: { mode: (typeof MODES)[number]; lead: boolean; delay: number }) {
  const t = useT()
  const ref = useRef<HTMLAnchorElement>(null)
  const raf = useRef(0)
  const tilt = (e: PointerEvent<HTMLAnchorElement>) => {
    if (e.pointerType !== 'mouse') return
    const el = ref.current
    if (!el) return
    const r = el.getBoundingClientRect()
    const x = (e.clientX - r.left) / r.width - 0.5
    const y = (e.clientY - r.top) / r.height - 0.5
    cancelAnimationFrame(raf.current)
    raf.current = requestAnimationFrame(() => {
      el.style.setProperty('--rx', `${(-y * (lead ? 5 : 7)).toFixed(2)}deg`)
      el.style.setProperty('--ry', `${(x * (lead ? 6 : 8)).toFixed(2)}deg`)
      el.style.setProperty('--mx', `${((x + 0.5) * 100).toFixed(1)}%`)
      el.style.setProperty('--my', `${((y + 0.5) * 100).toFixed(1)}%`)
    })
  }
  const rest = () => {
    cancelAnimationFrame(raf.current)
    ref.current?.style.setProperty('--rx', '0deg')
    ref.current?.style.setProperty('--ry', '0deg')
  }
  return (
    <Reveal className={`lp-mode-cell lp-mode-cell--${mode}${lead ? ' lp-mode-cell--lead' : ''}`} delay={delay} dur=".8s">
      <a ref={ref} href={`${ORDER_HREF}#mode=${mode}`} className={`lp-mode-card lp-mode-card--${mode}`} onPointerMove={tilt} onPointerLeave={rest}>
        <span className="lp-mode-aura" aria-hidden="true" />
        <span className="lp-mode-glow" aria-hidden="true" />
        <span className="lp-mode-top">
          <span className="lp-mode-num" aria-hidden="true">{String(MODES.indexOf(mode) + 1).padStart(2, '0')}</span>
          <span className="lp-mode-tag"><b className="lp-flag lp-flag--you">{t(`lp.mode.${mode}.tag`)}</b></span>
        </span>
        <div className="lp-mode-body">
          <h3>{t(`lp.mode.${mode}.title`)}</h3>
          <p>{t(`lp.mode.${mode}.copy`)}</p>
        </div>
        {mode === 'text' && (
          <div className="lp-sample" aria-hidden="true">
            <span className="lp-sample-line">
              <span className="lp-sample-ink">{SAMPLE}</span>
              <i className="lp-sample-nib"><b className="lp-flag lp-flag--ai">{ROBOT}</b></i>
            </span>
          </div>
        )}
        {mode === 'upload' && <UploadArt />}
        {mode === 'draw' && <DrawArt you={t('lp.modes.you')} />}
        <span className="lp-mode-link"><span>{t(`lp.mode.${mode}.link`)}</span></span>
      </a>
    </Reveal>
  )
}

export default function Modes() {
  const t = useT()
  const { ref, seen } = useReveal<HTMLElement>()
  // Played again when the pointer comes back to the heading, as if someone edited the line once more.
  const [round, setRound] = useState(0)
  const last = useRef(0)
  useEffect(() => { last.current = performance.now() }, [round])
  const again = () => {
    if (performance.now() - last.current > 2600) setRound((r) => r + 1)
  }
  return (
    <section id="modes" ref={ref} className="lp-modes" data-on={seen || undefined}>
      <div className="lp-modes-inner">
        <Reveal className="lp-modes-head" dur=".8s">
          <h2 key={round} className="lp-h2-modes" onPointerEnter={again}>
            <Title text={t('lp.modes.title')} you={t('lp.modes.you')} />
          </h2>
          <p className="lp-modes-lede">{t('lp.modes.lede')}</p>
        </Reveal>

        <div className="lp-mode-grid">
          {MODES.map((m, i) => <ModeCard key={m} mode={m} lead={i === 0} delay={i * 0.12} />)}
        </div>
      </div>
    </section>
  )
}
