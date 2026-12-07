import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowCounterClockwise, DeviceTablet, PencilSimple, Play, Waveform } from '@phosphor-icons/react'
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
 * Under it the five ways as numbered columns side by side, in one screen like the hero and the FR3 section (owner
 * 2026-12-08, after a reference): the open column is in the other colour of the page and shows its scene, copy and link;
 * the closed ones show their number, their name and a cut of their scene. The learned handwriting (order type OT-2) is
 * told in two ways, its two moments: the first time the visitor fills in a sample sheet and the AI learns it; every time
 * after, a new message writes itself in that hand. Then typed text with a template, a photo of handwriting, a tablet.
 * Every letter of handwriting is the robot's own strokes (`learnedStrokes.ts`), never a web font.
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


/** Sample messages in the list of the second card: sample customer content (AGENTS.md exceptions), stays Vietnamese. */
const SENT = ['Gửi mẹ, con nhớ mẹ nhiều', 'Chúc mừng sinh nhật em', 'Cảm ơn thầy cô', 'An khang thịnh vượng'] as const
/** The typed message of the text card: the words of `TEMPLATE_SAMPLE`, so the preview under it writes the same line. */
const TYPED = 'Bình an hạnh phúc'

type Kind = 'learn' | 'again' | 'text' | 'upload' | 'draw'

/** A white chip with a square mark, a bold line and a small line. */
function Chip({ ink, icon, title, sub, className }: { ink?: boolean; icon: ReactNode; title: string; sub: string; className: string }) {
  return (
    <span className={`lp-bn-panel lp-bn-chip ${className}`}>
      <span className={`lp-bn-ico${ink ? ' lp-bn-ico--ink' : ''}`}>{icon}</span>
      <span><b>{title}</b><em>{sub}</em></span>
    </span>
  )
}

/** Card 1: the first time. The sample sheet fills in box by box and the bar of learned boxes grows. */
function FirstArt() {
  const t = useT()
  return (
    <>
      <span className="lp-bn-rings" />
      <Chip className="lp-bn-at-l" icon={<PencilSimple size={22} />} title={t('lp.mode.learn.first')} sub={t('lp.mode.learn.sheet')} />
      <Chip className="lp-bn-at-r" ink icon={<Waveform size={22} />} title={t('lp.mode.learn.ai')} sub={t('lp.mode.learn.boxes', { n: 142, total: 194 })} />
      <span className="lp-bn-dash lp-bn-dash--l" />
      <span className="lp-bn-dash lp-bn-dash--r" />
      <span className="lp-bn-panel lp-bn-sheet">
        <span className="lp-bn-sheet-head"><span>{t('lp.mode.learn.page', { n: 1, total: 3 })}</span><span className="lp-bn-pct" /></span>
        <span className="lp-bn-boxes">
          {SAMPLE_GLYPHS.map((g, i) => (
            <span key={i} className="lp-bn-box" style={{ ['--i' as string]: i }}><Ink s={g} /></span>
          ))}
          <span className="lp-bn-box lp-bn-box--empty" />
          <span className="lp-bn-box lp-bn-box--empty" />
        </span>
        <span className="lp-bn-bar"><i /></span>
      </span>
    </>
  )
}

/** Card 2: every time after. The list of messages already written, and in front a new one writing itself, again and again. */
function AgainArt({ on }: { on: boolean }) {
  const t = useT()
  const [turn, setTurn] = useState(0)
  useEffect(() => {
    if (!on || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const every = window.setInterval(() => setTurn((n) => n + 1), 3600)
    return () => window.clearInterval(every)
  }, [on])
  const states = ['done', 'done', 'writing', 'draft'] as const
  return (
    <>
      <span className="lp-bn-rings lp-bn-rings--r" />
      <span className="lp-bn-panel lp-bn-list">
        <b className="lp-bn-list-title">{t('lp.mode.again.list')}</b>
        {SENT.map((m, i) => (
          <span key={m} className={`lp-bn-row${states[i] === 'draft' ? ' lp-bn-row--dim' : ''}`}>
            <b>{t('lp.mode.learn.next', { n: i + 2 })}</b>
            <span>{m}</span>
            <span className="lp-bn-pill">{t(`lp.mode.again.${states[i]}`)}</span>
          </span>
        ))}
      </span>
      <span className="lp-bn-panel lp-bn-note">
        <span className="lp-bn-note-head"><b className="lp-bn-flag">{t('lp.mode.learn.next', { n: 128 + turn })}</b><em>{t('lp.mode.learn.nextNote')}</em></span>
        <span className="lp-bn-paper lp-bn-paper--ruled">
          <span key={turn} className="lp-bn-write"><Ink s={LEARNED_PHRASES[turn % LEARNED_PHRASES.length]} /></span>
        </span>
      </span>
      <Chip className="lp-bn-at-br" ink icon={<ArrowCounterClockwise size={22} />} title={t('lp.mode.again.repeat')} sub={t('lp.mode.again.noRewrite')} />
    </>
  )
}

/** Card 3: typed text. The message box, the style chips, the big preview button, and the line the robot will write. */
function TextArt() {
  const t = useT()
  return (
    <>
      <span className="lp-bn-panel lp-bn-input">
        <em>{t('lp.mode.text.label')}</em>
        <span className="lp-bn-typed">{TYPED}<i /></span>
        <span className="lp-bn-pills">
          <span className="lp-bn-pill lp-bn-pill--on">{t('lp.mode.text.s1')}</span>
          <span className="lp-bn-pill">{t('lp.mode.text.s2')}</span>
          <span className="lp-bn-pill">{t('lp.mode.text.s3')}</span>
        </span>
      </span>
      <span className="lp-bn-ico lp-bn-ico--ink lp-bn-float"><PencilSimple size={24} /></span>
      <span className="lp-bn-cta"><PencilSimple size={22} />{t('lp.mode.text.preview')}</span>
      <span className="lp-bn-paper lp-bn-preview"><span className="lp-bn-write"><Ink s={TEMPLATE_SAMPLE} /></span></span>
    </>
  )
}

/** Card 4: a photo. The steps the photo goes through beside a phone where the strokes are traced over the picture. */
function UploadArt() {
  const t = useT()
  return (
    <>
      <span className="lp-bn-rings lp-bn-rings--sm" />
      <span className="lp-bn-steps">
        <span className="lp-bn-step">{t('lp.mode.upload.s1')}</span>
        <span className="lp-bn-step lp-bn-step--on">{t('lp.mode.upload.s2')}</span>
        <span className="lp-bn-step lp-bn-step--dim">{t('lp.mode.upload.s3')}</span>
      </span>
      <span className="lp-bn-phone">
        <span className="lp-bn-screen">
          <span className="lp-bn-screen-bar">{t('lp.mode.upload.done', { n: 3 })}</span>
          <svg className="lp-bn-photo" viewBox="10 40 130 96">
            {PHOTO_LINES.map((d) => <path key={d} d={d} className="lp-bn-raw" />)}
            {PHOTO_LINES.map((d, i) => <path key={i} d={d} pathLength={1} className="lp-bn-trace" style={{ animationDelay: `${0.6 + i * 0.35}s` }} />)}
          </svg>
          <span className="lp-bn-screen-btn">{t('lp.mode.upload.use')}</span>
        </span>
      </span>
    </>
  )
}

/** Card 5: the tablet. The canvas tools as tiles; the black one in the middle draws the visitor's stroke. */
function DrawArt() {
  const icons = { pen: PencilSimple, pressure: Waveform, undo: ArrowCounterClockwise, replay: Play, tablet: DeviceTablet }
  const tiles = ['pen', '', 'pressure', '', '', 'stroke', 'undo', '', 'replay', '', 'tablet', ''] as const
  return (
    <span className="lp-bn-tiles">
      {tiles.map((name, i) => {
        if (name === 'stroke') {
          return (
            <span key={i} className="lp-bn-tile lp-bn-tile--ink">
              <svg viewBox="0 0 232 150"><path d={SIGNATURE} pathLength={1} className="lp-bn-sign" /></svg>
            </span>
          )
        }
        if (!name) return <span key={i} className="lp-bn-tile lp-bn-tile--ghost" />
        const Icon = icons[name]
        return <span key={i} className="lp-bn-tile"><Icon size={30} /></span>
      })}
    </span>
  )
}

/** The five ways, in the order they are told: the learned hand (its two moments), then typed text, a photo, the tablet. */
const MODES: { kind: Kind; href: string; wide?: boolean }[] = [
  { kind: 'learn', href: ORDER_HREF, wide: true },
  { kind: 'again', href: '/account/styles', wide: true },
  { kind: 'text', href: `${ORDER_HREF}#mode=text` },
  { kind: 'upload', href: `${ORDER_HREF}#mode=upload` },
  { kind: 'draw', href: `${ORDER_HREF}#mode=draw` },
]
/** Each scene is laid out at this size and scaled to the row, the same scale open or closed, so opening a column only
 *  uncovers more of it and nothing jumps. */
const SCENE = { wide: [600, 400], narrow: [380, 400] } as const
/** How much wider the open column is than a closed one. */
const GROW = 2.6
/** Room the number at the top and the words at the foot take in a column (px), the scene gets the rest. */
const TOP = 64
const FOOT = 176
const GAP = 12

function Scene({ kind, on }: { kind: Kind; on: boolean }) {
  if (kind === 'learn') return <FirstArt />
  if (kind === 'again') return <AgainArt on={on} />
  if (kind === 'text') return <TextArt />
  if (kind === 'upload') return <UploadArt />
  return <DrawArt />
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

  // The site header floats over the page on wide screens and grows to two rows on some widths: the section keeps its
  // heading clear of it by its real height (0 when the header scrolls with the page).
  useEffect(() => {
    const el = ref.current
    const head = document.querySelector<HTMLElement>('.lp-header')
    if (!el || !head) return
    const put = () => el.style.setProperty('--lp-head', `${getComputedStyle(head).position === 'fixed' ? head.offsetHeight : 0}px`)
    const ro = new ResizeObserver(put)
    ro.observe(head)
    window.addEventListener('resize', put)
    put()
    return () => { ro.disconnect(); window.removeEventListener('resize', put) }
  }, [ref])

  // Columns side by side, one open (owner 2026-12-08, after a reference of numbered columns with a cut picture in each):
  // the column under the pointer, or focused, or tapped, opens and turns to the other colour of the page (black on the light
  // page, white on the dark one), lifts a little, and its scene comes up in full colour and plays again. The last one opened
  // stays open. Widths and the scene's scale are worked out from the row's size, so the words keep their lines while a
  // column opens.
  const [active, setActive] = useState(0)
  const [plays, setPlays] = useState(0)
  const open = (i: number) => {
    if (i === active) return
    setActive(i)
    setPlays((n) => n + 1)
  }
  // A column opens when the pointer rests on it for a moment, so sweeping across the row does not open each one in turn.
  const intent = useRef(0)
  const rest = (i: number) => {
    window.clearTimeout(intent.current)
    intent.current = window.setTimeout(() => open(i), 110)
  }
  useEffect(() => () => window.clearTimeout(intent.current), [])
  const rowRef = useRef<HTMLOListElement>(null)
  useLayoutEffect(() => {
    const row = rowRef.current
    if (!row) return
    const put = () => {
      const { width, height } = row.getBoundingClientRect()
      const stacked = window.matchMedia('(max-width:900px)').matches
      const col = (width - GAP * (MODES.length - 1)) / (MODES.length - 1 + GROW)
      const fit = stacked ? Math.min(0.8, (width - 32) / SCENE.wide[0]) : Math.max(0.4, Math.min((height - TOP - FOOT) / SCENE.wide[1], (col * GROW - 24) / SCENE.wide[0], 1.1))
      row.style.setProperty('--col', `${col}px`)
      row.style.setProperty('--col-on', `${col * GROW}px`)
      row.style.setProperty('--fit', String(fit))
    }
    const ro = new ResizeObserver(put)
    ro.observe(row)
    put()
    return () => ro.disconnect()
  }, [])

  return (
    <section id="modes" ref={ref} className="lp-modes" data-on={seen || undefined}>
      <div className="lp-modes-inner">
        <Reveal className="lp-modes-head" dur=".8s">
          <h2 key={round} className="lp-h2-modes" onPointerEnter={again}>
            <Title text={t('lp.modes.title')} you={t('lp.modes.you')} />
          </h2>
          <p className="lp-modes-lede">{t('lp.modes.lede')}</p>
        </Reveal>

        <Reveal className="lp-ac-wrap" delay={0.15} dur=".8s">
          <ol ref={rowRef} className="lp-ac" style={{ ['--grow' as string]: GROW }}>
            {MODES.map((m, i) => {
              const on = i === active
              const [w, h] = m.wide ? SCENE.wide : SCENE.narrow
              return (
                <li
                  key={m.kind}
                  className={`lp-ac-item${on ? ' lp-ac-item--on' : ''}`}
                  onPointerEnter={(e) => { if (e.pointerType === 'mouse') rest(i) }}
                  onPointerLeave={() => window.clearTimeout(intent.current)}
                  onClick={() => open(i)}
                >
                  <div className="lp-ac-top">
                    <span className="lp-ac-rule" aria-hidden="true" />
                    <span className="lp-ac-num">{String(i + 1).padStart(2, '0')}</span>
                    <span className="lp-bn-flag lp-ac-tag" aria-hidden="true">{t(`lp.mode.${m.kind}.tag`)}</span>
                  </div>
                  <div className="lp-ac-art" aria-hidden="true">
                    <div key={on ? `on-${plays}` : 'off'} className="lp-ac-scene" style={{ width: w, height: h }}>
                      <Scene kind={m.kind} on={on} />
                    </div>
                  </div>
                  <div className="lp-ac-foot">
                    <h3 className="lp-ac-title">
                      <button type="button" className="lp-ac-pick" aria-expanded={on} aria-controls={`lp-ac-${m.kind}`} onFocus={() => open(i)}>
                        {t(`lp.mode.${m.kind}.title`)}
                      </button>
                    </h3>
                    <div id={`lp-ac-${m.kind}`} className="lp-ac-more" inert={!on}>
                      <div>
                        <p>{t(`lp.mode.${m.kind}.copy`)}</p>
                        <a className="lp-ac-go" href={m.href}>{t(`lp.mode.${m.kind}.link`)}</a>
                      </div>
                    </div>
                  </div>
                </li>
              )
            })}
          </ol>
        </Reveal>
      </div>
    </section>
  )
}
