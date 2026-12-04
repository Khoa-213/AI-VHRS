import { lazy, Suspense, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { createPortal } from 'react-dom'
import { useT, useTn } from '../../../../i18n'
import { startGallery, useGallery, type GalleryPiece } from '../../../../services/gallery'
import GalleryDetail from './GalleryDetail'
import './gallery.css'

/** The 3D walk brings three.js with it, so it is fetched only when a piece is opened. */
const GalleryFlight = lazy(() => import('./GalleryFlight'))

/*
 * The landing page's gallery: written sheets pinned with wooden clothes pegs to a sagging length of twine, like prints
 * left to dry in a workshop (owner 2026-12-04: the brass rail and wooden frames looked made by a machine, the tray tiles
 * too stiff; it should feel made by hand, and the visitor should be able to run the line).
 * The line runs on its own; the visitor can drag or swipe it, scroll it sideways (trackpad, Shift + wheel) or push it with
 * the arrow keys, and it glides on and slows down. Each sheet is a small pendulum: it swings back when the line speeds up
 * or stops, and the twine follows the pegs, with a slow ripple that grows with the speed. Pointing at the line slows it to
 * a stop; the sheet under the pointer straightens, lifts and tugs the twine down. A click opens the piece: a short 3D walk
 * (`GalleryFlight`), then its detail card (`GalleryDetail`). Every picture comes from the backend (`services/gallery.ts`).
 */

const SPEED = 34 // px per second, on its own
/** Past this, a press on the line is a drag and not a click. */
const DRAG_START = 6
/** ISO sheets, portrait: the shape of a sheet before its picture is in. */
const SHEET_ASPECT = 0.707
const LINE_Y = 26
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))
/** Small differences that keep the line from looking drawn by a machine, the same on every visit. */
const jitter = (i: number, k: number) => ((((i + 1) * 9301 + k * 49297) % 233280) / 233280) * 2 - 1

interface Pinned {
  piece: GalleryPiece | null
  index: number
  w: number
  h: number
  /** Room on the line, the sheet in the middle. */
  slot: number
  /** Where the pegs grip the sheet, from its left edge. */
  pegs: number[]
  sag: number
  tilt: number
}

function webgl(): boolean {
  try {
    const canvas = document.createElement('canvas')
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'))
  } catch {
    return false
  }
}

/** A wooden clothes peg seen from the front: two jaws of light wood and the steel spring across them. */
function Peg({ x, y, tilt }: { x: number; y: number; tilt: number }) {
  return (
    <svg className="gw-peg" aria-hidden="true" width="14" height="38" viewBox="0 0 14 38" style={{ left: x - 7, top: y - 12, transform: `rotate(${tilt}deg)` }}>
      <rect x="1.2" y="0.5" width="11.6" height="37" rx="2.2" className="gw-peg-wood" />
      <path d="M7 1v36" className="gw-peg-split" />
      <path d="M3 4.5c1.2 6 1.2 26 0 30M10.6 6c-.8 8-.8 22 0 28" className="gw-peg-grain" />
      <rect x="0.4" y="13" width="13.2" height="3.4" rx="1.4" className="gw-peg-spring" />
      <rect x="1.2" y="0.5" width="11.6" height="37" rx="2.2" className="gw-peg-edge" />
    </svg>
  )
}

export default function GalleryWall() {
  const t = useT()
  const tn = useTn()
  const root = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const { pieces, failed } = useGallery()
  const [hot, setHot] = useState<number | null>(null)
  const [open, setOpen] = useState<{ index: number; stage: 'flight' | 'detail' } | null>(null)
  const opener = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const node = root.current
    if (!node) return
    const measure = () => setWidth(node.clientWidth)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  // Asked for as soon as the page is up and the browser has a free moment, so the line is ready before it is scrolled to.
  useEffect(() => {
    const idle = window.requestIdleCallback ?? ((cb: () => void) => window.setTimeout(cb, 200))
    idle(() => startGallery())
  }, [])

  const tall = Math.round(clamp(width * 0.16, 170, 250))

  /** One lap of the line: the pieces, repeated until a lap is wider than the window so the loop has no hole. */
  const lap = useMemo<Pinned[]>(() => {
    const pin = (piece: GalleryPiece | null, index: number, i: number): Pinned => {
      const a = clamp(piece?.aspect ?? SHEET_ASPECT, 0.4, 2.5)
      const w = Math.round(Math.min(tall * a, tall * 1.45))
      const h = Math.round(w / a)
      // A narrow sheet hangs from one peg now and then; the others from two, never quite at the same places.
      const one = w < tall * 0.8 && i % 3 === 2
      const pegs = one ? [w * (0.5 + jitter(i, 1) * 0.06)] : [w * (0.16 + jitter(i, 2) * 0.04), w * (0.84 + jitter(i, 3) * 0.04)]
      return {
        piece, index, w, h, pegs,
        slot: Math.round(w + tall * (0.3 + Math.abs(jitter(i, 4)) * 0.12)),
        sag: Math.round(4 + Math.abs(jitter(i, 5)) * 3 + (w / tall) * 2),
        tilt: one ? jitter(i, 6) * 2.4 : jitter(i, 7) * 0.9,
      }
    }
    if (!pieces) return Array.from({ length: 8 }, (_, i) => pin(null, i, i))
    const out: Pinned[] = []
    let total = 0
    for (let i = 0; out.length < pieces.length || total < Math.max(width, 900) + tall * 2; i++) {
      const item = pin(pieces[i % pieces.length], i % pieces.length, i)
      out.push(item)
      total += item.slot
      if (i > 60) break
    }
    return out
  }, [pieces, width, tall])

  const lapWidth = lap.reduce((sum, f) => sum + f.slot, 0)
  const stageH = Math.round(lap.reduce((m, f) => Math.max(m, LINE_Y + f.sag + 6 + f.h), 0) + 70)

  const stageRef = useRef<HTMLDivElement>(null)
  const trackRef = useRef<HTMLDivElement>(null)
  const ropeRef = useRef<SVGSVGElement>(null)
  const hotRef = useRef<number | null>(null)
  hotRef.current = hot
  const openRef = useRef(false)
  openRef.current = !!open
  /** The line's motion, outside React: where it is, how fast it goes and who holds it. */
  const motion = useRef({ x: 0, v: 0, hover: false, focus: false, drag: false, dragged: false, lastMove: 0, kick: 0 })
  const press = useRef<{ id: number; x: number; y: number; x0: number; t: number } | null>(null)

  /** Where each sheet starts on one lap of the line. */
  const starts = useMemo(() => {
    let x = 0
    return lap.map((f) => { const at = x; x += f.slot; return at })
  }, [lap])

  useEffect(() => {
    const stage = stageRef.current
    const track = trackRef.current
    const rope = ropeRef.current
    if (!stage || !track || !rope) return
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const ready = !!pieces
    const m = motion.current
    const n = lap.length
    const swings = [...track.querySelectorAll<HTMLElement>('.gw-swing')]
    const paths = [...rope.querySelectorAll('path')]
    const angle = lap.map((f) => f.tilt)
    const spin = new Array(n).fill(0)
    const drop = new Array(n).fill(0)
    const fall = new Array(n).fill(0)
    let last = performance.now()
    let before = m.v
    let pull = 0
    let raf = 0

    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      const lapW = lapWidth
      if (!m.drag) {
        const target = !ready || still || m.hover || m.focus || openRef.current ? 0 : -SPEED
        m.v += (target - m.v) * (1 - Math.exp(-dt * 1.5))
        m.x += m.v * dt
      } else if (now - m.lastMove > 70) {
        m.v *= Math.exp(-dt * 12) // held still: the line stops under the finger
      }
      m.x = ready && lapW > 0 ? (((m.x % lapW) - lapW) % lapW) : 0
      track.style.transform = `translate3d(${m.x.toFixed(2)}px,0,0)`

      // How hard the line is pulled, smoothed: what swings the sheets.
      const a = dt > 0 ? (m.v - before) / dt : 0
      before = m.v
      pull += (a - pull) * Math.min(1, dt * 10)
      const kick = m.kick
      m.kick = 0
      const t = now / 1000
      for (let i = 0; i < n; i++) {
        const f = lap[i]
        const one = f.pegs.length === 1
        const lit = hotRef.current === f.index && !!f.piece?.image
        const breeze = still || lit ? 0 : (one ? 1.3 : 0.35) * Math.sin(t * ((2 * Math.PI) / (4.6 + (i % 5) * 0.8)) + i * 1.7)
        const rest = (lit ? 0 : f.tilt) + breeze
        if (still) { angle[i] = rest; spin[i] = 0 } else {
          const stiff = one ? 26 : 70
          spin[i] += (-stiff * (angle[i] - rest) - (one ? 1.8 : 4.5) * spin[i] + pull * (one ? 0.02 : 0.006)) * dt
          angle[i] = clamp(angle[i] + spin[i] * dt, -18, 18)
        }
        // The pegs sit on a springy cord: a sheet that is picked tugs it down, a grab or a throw makes them all bounce.
        fall[i] += (-110 * (drop[i] - (lit ? 5 : 0)) - 7 * fall[i]) * dt + kick * (0.6 + 0.4 * Math.sin(i * 2.3))
        drop[i] += fall[i] * dt
        if (still) { drop[i] = lit ? 5 : 0; fall[i] = 0 }
      }
      for (let j = 0; j < swings.length; j++) {
        const i = j % n
        swings[j].style.transform = `translate3d(0,${drop[i].toFixed(2)}px,0) rotate(${angle[i].toFixed(3)}deg)`
      }

      // The twine, drawn again each frame through the pegs where they are now.
      const W = stage.clientWidth
      const pts: { x: number; y: number; s: number }[] = []
      for (let k = 0; k < (ready ? 2 : 1); k++) {
        const base = m.x + k * lapW
        for (let i = 0; i < n; i++) {
          const f = lap[i]
          const sx = base + starts[i] + Math.round((f.slot - f.w) / 2)
          if (sx + f.w < -80 || sx > W + 80) continue
          const cos = Math.cos((angle[i] * Math.PI) / 180)
          const sin = Math.sin((angle[i] * Math.PI) / 180)
          for (const px of f.pegs) {
            const dx = px - f.w / 2
            pts.push({ x: sx + f.w / 2 + dx * cos, y: LINE_Y + f.sag + drop[i] + dx * sin, s: k * n + i })
          }
        }
      }
      const swell = 1.1 + Math.min(4.5, Math.abs(m.v) / 110)
      const wave = (x: number) => LINE_Y + 2.5 + swell * Math.sin(x * 0.011 - t * 1.7)
      let d = `M-60 ${wave(-60).toFixed(1)}`
      let prev = { x: -60, y: wave(-60), s: -1 }
      for (const p of [...pts, { x: W + 60, y: wave(W + 60), s: -2 }]) {
        if (p.s === prev.s) {
          d += ` Q${((prev.x + p.x) / 2).toFixed(1)} ${(Math.max(prev.y, p.y) + 2).toFixed(1)} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`
        } else {
          const mx = (prev.x + p.x) / 2
          const my = wave(mx)
          d += ` C${(prev.x + (mx - prev.x) * 0.5).toFixed(1)} ${prev.y.toFixed(1)} ${(mx - (mx - prev.x) * 0.45).toFixed(1)} ${my.toFixed(1)} ${mx.toFixed(1)} ${my.toFixed(1)}`
          d += ` C${(mx + (p.x - mx) * 0.45).toFixed(1)} ${my.toFixed(1)} ${(p.x - (p.x - mx) * 0.5).toFixed(1)} ${p.y.toFixed(1)} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`
        }
        prev = p
      }
      for (const path of paths) path.setAttribute('d', d)
      raf = requestAnimationFrame(tick)
    }
    // Only while the line is on screen: no work, and no battery, for a part of the page nobody looks at.
    const seen = new IntersectionObserver(([entry]) => {
      cancelAnimationFrame(raf)
      if (entry.isIntersecting) { last = performance.now(); raf = requestAnimationFrame(tick) }
    })
    seen.observe(stage)

    // Sideways scrolling (a trackpad, or Shift with a mouse wheel) throws the line; plain scrolling still scrolls the page.
    const wheel = (e: WheelEvent) => {
      const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0
      if (!d || !ready) return
      e.preventDefault()
      m.v = clamp(m.v - d * 7, -2600, 2600)
    }
    stage.addEventListener('wheel', wheel, { passive: false })
    return () => {
      cancelAnimationFrame(raf)
      seen.disconnect()
      stage.removeEventListener('wheel', wheel)
    }
  }, [lap, starts, lapWidth, pieces])

  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (!pieces || (e.pointerType === 'mouse' && e.button !== 0)) return
    press.current = { id: e.pointerId, x: e.clientX, y: e.clientY, x0: motion.current.x, t: performance.now() }
  }
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    const p = press.current
    const m = motion.current
    if (!p || p.id !== e.pointerId) return
    const dx = e.clientX - p.x
    if (!m.drag) {
      if (Math.abs(dx) < DRAG_START || Math.abs(dx) < Math.abs(e.clientY - p.y)) return
      m.drag = true
      m.kick = 40
      setHot(null)
      stageRef.current?.setPointerCapture(e.pointerId)
      stageRef.current?.setAttribute('data-drag', '')
    }
    const now = performance.now()
    const x = p.x0 + dx
    const dtm = Math.max(8, now - m.lastMove) / 1000
    m.v = m.v * 0.5 + ((x - m.x) / dtm) * 0.5
    m.x = x
    m.lastMove = now
  }
  const up = (e: PointerEvent<HTMLDivElement>) => {
    const m = motion.current
    if (press.current?.id !== e.pointerId) return
    press.current = null
    if (!m.drag) return
    m.drag = false
    m.dragged = true
    m.v = clamp(m.v, -3000, 3000)
    m.kick = 30
    stageRef.current?.removeAttribute('data-drag')
    window.setTimeout(() => { m.dragged = false }, 0)
  }
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!pieces || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight')) return
    e.preventDefault()
    motion.current.v += e.key === 'ArrowLeft' ? 520 : -520
  }

  const show = (index: number, from: HTMLElement, byKeyboard: boolean) => {
    // A sheet opened with the mouse must not keep the focus afterwards: a focused sheet holds the line still.
    opener.current = byKeyboard ? from : null
    if (!byKeyboard) from.blur()
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    setOpen({ index, stage: still || !webgl() ? 'detail' : 'flight' })
  }
  const close = () => {
    setOpen(null)
    setHot(null)
    opener.current?.focus({ preventScroll: true })
    opener.current = null
  }

  if (failed) return null
  const nameOf = (p: GalleryPiece) => (p.source === 'sample' ? tn(p.title) : p.title)
  const current = hot !== null && pieces ? pieces[hot] : null

  const set = (hidden: boolean) => (
    <ul className="gw-set" aria-hidden={hidden || undefined}>
      {lap.map((f, i) => {
        const p = f.piece
        const left = Math.round((f.slot - f.w) / 2)
        const pinY = LINE_Y + f.sag
        const lit = !hidden && hot === f.index && !!p?.image
        return (
          <li key={i} className="gw-hang" style={{ width: f.slot, height: stageH }}>
            <span
              className="gw-swing"
              data-lit={lit || undefined}
              style={{
                left, top: pinY, width: f.w,
                transformOrigin: `${f.w / 2}px 0px`,
              }}
            >
              <button
                type="button"
                className="gw-sheet"
                data-lit={lit || undefined}
                disabled={!p?.image}
                tabIndex={hidden ? -1 : 0}
                aria-label={p ? t('lp.gw.frameAria', { name: nameOf(p) }) : undefined}
                style={{ top: 6, width: f.w, height: f.h, background: p?.tone || undefined }}
                onPointerEnter={() => p && setHot(f.index)}
                onPointerLeave={() => setHot((v) => (v === f.index ? null : v))}
                onFocus={() => p && setHot(f.index)}
                onBlur={() => setHot((v) => (v === f.index ? null : v))}
                onClick={(e) => p?.image && show(f.index, e.currentTarget, e.detail === 0)}
              >
                {p?.image ? <img src={p.image} alt="" draggable={false} decoding="async" className="gw-img" /> : <span className="gw-wait" aria-hidden="true" />}
                <span className="gw-paper" aria-hidden="true" />
              </button>
              {f.pegs.map((x, k) => <Peg key={k} x={x} y={0} tilt={jitter(i, 10 + k) * 5} />)}
            </span>
          </li>
        )
      })}
    </ul>
  )

  return (
    <div className="gw" ref={root} data-ready={pieces ? '' : undefined} data-open={open ? '' : undefined} role="group" aria-label={t('lp.marquee')}>
      <div
        ref={stageRef}
        className="gw-stage"
        style={{ height: stageH }}
        onPointerEnter={(e) => { if (e.pointerType === 'mouse') motion.current.hover = true }}
        onPointerLeave={() => { motion.current.hover = false }}
        onPointerDown={down}
        onPointerMove={drag}
        onPointerUp={up}
        onPointerCancel={up}
        onClickCapture={(e) => { if (motion.current.dragged) { e.preventDefault(); e.stopPropagation() } }}
        onFocus={() => { motion.current.focus = true }}
        onBlur={() => { motion.current.focus = false }}
        onKeyDown={key}
      >
        <svg ref={ropeRef} className="gw-twine" aria-hidden="true" width="100%" height={LINE_Y + 40}>
          <path className="gw-twine-shadow" />
          <path className="gw-twine-body" />
          <path className="gw-twine-twist" />
        </svg>
        <div ref={trackRef} className="gw-track">
          {set(false)}
          {pieces && set(true)}
        </div>
      </div>
      <div className="gw-caption" aria-live="polite">
        {current ? (
          <>
            <p className="gw-caption-title">{nameOf(current)}</p>
            <p className="gw-caption-sub">
              {current.inkHex && <i className="gw-ink" style={{ background: current.inkHex }} aria-hidden="true" />}
              {[current.paper, current.ink].filter(Boolean).join(' · ')}{current.paper || current.ink ? ' · ' : ''}<span>{t('lp.gw.open')}</span>
            </p>
          </>
        ) : (
          <p className="gw-caption-sub">{t(pieces ? 'lp.gw.caption' : 'lp.gw.loading')}</p>
        )}
      </div>

      {open && pieces && createPortal(
        open.stage === 'flight' ? (
          <Suspense fallback={<div className="gf" />}>
            <GalleryFlight pieces={pieces} index={open.index} onDone={() => setOpen({ index: open.index, stage: 'detail' })} onClose={close} />
          </Suspense>
        ) : (
          <GalleryDetail pieces={pieces} index={open.index} onClose={close} />
        ),
        document.body,
      )}
    </div>
  )
}
