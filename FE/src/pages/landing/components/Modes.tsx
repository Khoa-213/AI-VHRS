import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { ORDER_HREF } from '../../../constants'
import Reveal from '../../../components/ui/Reveal'
import { useReveal } from '../../../hooks/useReveal'
import { useT } from '../../../i18n'
import '../modes.css'
import { LEARNED_PHRASES, SAMPLE_GLYPHS, TEMPLATE_SAMPLE, type Strokes } from './learnedStrokes'

/*
 * The slogan "You hand over your handwriting, the AI learns its strokes and writes what you feel" (owner 2026-12-04:
 * livelier, centred, the two ideas stressed in the hero ring's colours). The heading is two people editing one line: the
 * visitor's cursor sweeps the colour over their part (`[[...]]` in `lp.modes.title`); the AI's cursor runs a highlighter over
 * its part (`{{...}}`), so the two ideas never look alike. Accents above and below the letters stay whole: every painted
 * layer reaches past the line box.
 * Four cards (owner 2026-12-05): the first and widest tells the slogan itself, the learned handwriting (order type OT-2):
 * the first time the visitor fills in a sample sheet and the AI learns each stroke; every time after, a new message is
 * written by itself in that hand. Then the three ways to give the words: typed text with a template, a photo of
 * handwriting, drawing on a tablet. Each card has one soft colour of its own, no gradient (owner 2026-12-05: softer, not
 * violet). Every letter on the cards is the robot's own strokes (`learnedStrokes.ts`), never a web font.
 */

/** The flag on the typing cursor: "the AI learns its strokes" is the AI's part (owner 2026-12-04). */
const ROBOT = 'AI'
/** Robot strokes as a drawing: a thin line of the current colour, as the pen writes it. */
function Ink({ s, className }: { s: Strokes; className?: string }) {
  return (
    <svg className={`lp-ink${className ? ` ${className}` : ''}`} viewBox={`-1 -1 ${s.w + 2} ${s.h + 2}`} width={s.w * 4} height={(s.h + 2) * 4}>
      <path d={s.d} />
    </svg>
  )
}

/** First the sample sheet fills in and the AI learns it; then, again and again, a new message writes itself in that hand. */
function LearnArt({ on }: { on: boolean }) {
  const t = useT()
  const [turn, setTurn] = useState(0)
  useEffect(() => {
    if (!on) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) { setTurn(1); return }
    let every = 0
    const first = window.setTimeout(() => {
      setTurn(1)
      every = window.setInterval(() => setTurn((n) => n + 1), 3600)
    }, 3300)
    return () => { window.clearTimeout(first); window.clearInterval(every) }
  }, [on])
  const shown = Math.max(turn, 1)
  return (
    <span className="lp-art lp-art--learn" aria-hidden="true">
      <span className="lp-learn-sheet">
        <span className="lp-learn-head"><b className="lp-flag lp-flag--you">{t('lp.mode.learn.first')}</b><em>{t('lp.mode.learn.firstNote')}</em></span>
        <span className="lp-learn-grid">
          {SAMPLE_GLYPHS.map((g, i) => (
            <span key={i} className="lp-learn-box" style={{ ['--i' as string]: i }}><Ink s={g} /></span>
          ))}
        </span>
        <span className="lp-learn-bar"><i /></span>
      </span>
      <svg className="lp-learn-thread" viewBox="0 0 80 44" width="80" height="44">
        <path d="M4 34 C22 4 50 2 70 24" pathLength={1} />
        <path d="M61 23 L71 25 L69 15" pathLength={1} />
      </svg>
      <span className="lp-learn-note" data-turn={turn}>
        <span className="lp-learn-head"><b className="lp-flag lp-flag--ai">{t('lp.mode.learn.next', { n: shown + 1 })}</b><em>{t('lp.mode.learn.nextNote')}</em></span>
        <span key={turn} className="lp-learn-line">
          <Ink s={LEARNED_PHRASES[(shown - 1) % LEARNED_PHRASES.length]} />
          <i className="lp-learn-nib" />
        </span>
      </span>
    </span>
  )
}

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
  // The scan is the AI reading the photo: its cursor rides the scan line, its ink is the card's colour.
  return (
    <span className="lp-art lp-art--photo" aria-hidden="true">
      <svg viewBox="0 0 150 170" width="150" height="170">
        <defs>
          <linearGradient id="lp-scan" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#fff" stopOpacity="0" />
            <stop offset=".85" stopColor="#fff" stopOpacity=".7" />
            <stop offset="1" style={{ stopColor: 'var(--tone)' }} />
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
  // On the tablet it is the visitor who draws: the nib carries their flag, the stroke the card's colour.
  return (
    <span className="lp-art lp-art--tablet" aria-hidden="true">
      <svg viewBox="0 0 232 150" width="232" height="150">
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

const MODES = ['learn', 'text', 'upload', 'draw'] as const

/*
 * The bento's "interlock" look (owner 2026-12-05, FE/bento_grid.md): the tiles are painted as one SVG behind the cards,
 * every inner edge a soft curve, the gaps drawn as a stroke in the page colour. Coordinates are grid cells; the edge maths
 * is the Cojeev Bento Grid's (MIT). Two layouts: four columns on a wide screen, two below 1100px; a phone shows plain tiles.
 */
type Tile = { mode: (typeof MODES)[number]; x: number; y: number; w: number; h: number }
type Grid = { cols: number; rows: number; tiles: Tile[] }
const WIDE: Grid = { cols: 4, rows: 2, tiles: [
  { mode: 'learn', x: 0, y: 0, w: 2, h: 2 }, { mode: 'text', x: 2, y: 0, w: 2, h: 1 },
  { mode: 'upload', x: 2, y: 1, w: 1, h: 1 }, { mode: 'draw', x: 3, y: 1, w: 1, h: 1 },
] }
const NARROW: Grid = { cols: 2, rows: 3, tiles: [
  { mode: 'learn', x: 0, y: 0, w: 2, h: 1 }, { mode: 'text', x: 0, y: 1, w: 2, h: 1 },
  { mode: 'upload', x: 0, y: 2, w: 1, h: 1 }, { mode: 'draw', x: 1, y: 2, w: 1, h: 1 },
] }
const SEED = 11
function rand(seed: number) {
  const v = (Math.imul(seed >>> 0, 1664525) + 1013904223) >>> 0
  return v / 4294967296
}
type Pt = [number, number]
function edge(x1: number, y1: number, x2: number, y2: number, outer: boolean): [Pt, Pt, Pt] {
  if (x1 > x2 || y1 > y2) {
    const [a, b] = edge(x2, y2, x1, y1, outer)
    return [b, a, [x2, y2]]
  }
  const dx = x2 - x1
  const dy = y2 - y1
  const amp = outer ? 0 : (rand(SEED + x1 * 73856093 + y1 * 19349663 + (dx ? 83492791 : 0)) - 0.5) * 0.26
  return [[x1 + dx / 3 + dy * amp, y1 + dy / 3 + dx * amp], [x1 + (dx * 2) / 3 + dy * amp, y1 + (dy * 2) / 3 + dx * amp], [x2, y2]]
}
function tilePath({ x, y, w, h }: Tile, g: Grid): string {
  let d = `M ${x} ${y}`
  const add = (a: number, b: number, c: number, e: number) => {
    const outer = (a === c && (a === 0 || a === g.cols)) || (b === e && (b === 0 || b === g.rows))
    const [p1, p2] = edge(a, b, c, e, outer)
    d += ` C ${p1.join(' ')} ${p2.join(' ')} ${c} ${e}`
  }
  for (let i = 0; i < w; i++) add(x + i, y, x + i + 1, y)
  for (let i = 0; i < h; i++) add(x + w, y + i, x + w, y + i + 1)
  for (let i = w; i > 0; i--) add(x + i, y + h, x + i - 1, y + h)
  for (let i = h; i > 0; i--) add(x, y + i, x, y + i - 1)
  return d + ' Z'
}
function Paint({ g, name }: { g: Grid; name: string }) {
  return (
    <svg className={`lp-mode-paint lp-mode-paint--${name}`} viewBox={`0 0 ${g.cols} ${g.rows}`} preserveAspectRatio="none" aria-hidden="true">
      {/* Plain strokes, no SVG filters (they made scrolling past this section stutter): each tile is filled and outlined
          in the edge colour, then the gaps are drawn over the middle of those outlines in the page colour, which leaves a
          hairline along every curved edge. */}
      <g className="lp-paint-tiles">
        {g.tiles.map((t) => <path key={t.mode} className={`lp-paint-${t.mode}`} d={tilePath(t, g)} vectorEffect="non-scaling-stroke" />)}
      </g>
      <g className="lp-paint-gaps">
        {g.tiles.map((t) => <path key={t.mode} d={tilePath(t, g)} vectorEffect="non-scaling-stroke" />)}
      </g>
    </svg>
  )
}

function ModeCard({ mode, lead, delay, on }: { mode: (typeof MODES)[number]; lead: boolean; delay: number; on: boolean }) {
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
      <a ref={ref} href={mode === 'learn' ? ORDER_HREF : `${ORDER_HREF}#mode=${mode}`} className={`lp-mode-card lp-mode-card--${mode}`} onPointerMove={tilt} onPointerLeave={rest}>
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
              <Ink s={TEMPLATE_SAMPLE} className="lp-sample-ink" />
              <i className="lp-sample-nib"><b className="lp-flag lp-flag--ai">{ROBOT}</b></i>
            </span>
          </div>
        )}
        {mode === 'learn' && <LearnArt on={on} />}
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
          <Paint g={WIDE} name="wide" />
          <Paint g={NARROW} name="narrow" />
          {MODES.map((m, i) => <ModeCard key={m} mode={m} lead={i === 0} delay={i * 0.1} on={seen} />)}
        </div>
      </div>
    </section>
  )
}
