import { lazy, Suspense, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react'
import { createPortal } from 'react-dom'
import { useT, useTn } from '../../../../i18n'
import { startGallery, useGallery, type GalleryPiece } from '../../../../services/gallery'
import GalleryDetail from './GalleryDetail'
import './gallery.css'

/** The 3D walk brings three.js with it, so it is fetched only when a piece is opened. */
const GalleryFlight = lazy(() => import('./GalleryFlight'))

/*
 * The landing page's gallery (owner 2026-12-05, after a reference): a title over a belt of portrait cards in 3D. The belt
 * is tilted away to the left: the nearest card is large on the right, the farther ones shrink and fade into the dark. On
 * its own it runs from right to left; the visitor can drag or swipe it either way, scroll it sideways (trackpad, Shift +
 * wheel) or push it with the arrow keys, and it glides on and slows down. Pointing at the belt slows it to a stop; the card
 * under the pointer comes forward. A click opens the piece: a short 3D walk (`GalleryFlight`), then its detail card
 * (`GalleryDetail`). Every picture comes from the backend (`services/gallery.ts`); the caption on a card is its name, paper
 * and ink.
 *
 * The belt is a flat row turned in 3D (CSS perspective + rotateY); GalleryWall only moves each card along the row every
 * frame and sets how much it has faded. The ends of the row are worked out from the stage's width so a card always comes
 * in beyond the right edge and leaves where it has faded out.
 */

const SPEED = 46 // px of the row per second, on its own
/** Past this, a press on the belt is a drag and not a click. */
const DRAG_START = 6
const CARD_ASPECT = 0.72
/** How far the belt is turned away. */
const TURN = (36 * Math.PI) / 180
const COS = Math.cos(TURN)
const SIN = Math.sin(TURN)
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))
const smooth = (a: number, b: number, x: number) => { const k = clamp((x - a) / (b - a), 0, 1); return k * k * (3 - 2 * k) }

function webgl(): boolean {
  try {
    const canvas = document.createElement('canvas')
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'))
  } catch {
    return false
  }
}

interface Geometry {
  /** Perspective distance, px. */
  persp: number
  cardH: number
  cardW: number
  gap: number
  /** The row's ends (in the row's own px, 0 at the stage's centre): faded out on the left, past the edge on the right. */
  from: number
  to: number
  stageH: number
}

/**
 * The point of the row (its own px, 0 at the stage's centre) seen `screen` px from the stage's centre. The row is turned so
 * its right side comes toward the viewer: a point at x is drawn at x·cos·P / (P − x·sin).
 */
const rowAt = (screen: number, persp: number) => (screen * persp) / (COS * persp + screen * SIN)

function geometry(width: number): Geometry {
  const w = Math.max(width, 320)
  const persp = Math.max(1000, w * 0.85)
  const cardH = Math.round(clamp(w * 0.19, 190, 330))
  const cardW = Math.round(cardH * CARD_ASPECT)
  const gap = Math.round(cardH * 0.17)
  // The right end: a card's width past the right edge. The left end: a little short of the left edge, where it has faded.
  const to = rowAt(w / 2, persp) + cardW
  const from = rowAt(-w / 2, persp) - cardW * 0.4
  return { persp, cardH, cardW, gap, from, to, stageH: Math.round(cardH * 1.7 + 40) }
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

  // Asked for as soon as the page is up and the browser has a free moment, so the belt is ready before it is scrolled to.
  useEffect(() => {
    const idle = window.requestIdleCallback ?? ((cb: () => void) => window.setTimeout(cb, 200))
    idle(() => startGallery())
  }, [])

  const g = useMemo(() => geometry(width), [width])
  const step = g.cardW + g.gap

  /** The cards on the belt: the pieces, repeated until they cover the whole row so the loop has no hole. */
  const cards = useMemo<{ piece: GalleryPiece | null; index: number }[]>(() => {
    const need = Math.ceil((g.to - g.from) / step) + 2
    if (!pieces) return Array.from({ length: need }, (_, i) => ({ piece: null, index: i }))
    const count = Math.max(need, pieces.length)
    return Array.from({ length: count }, (_, i) => ({ piece: pieces[i % pieces.length], index: i % pieces.length }))
  }, [pieces, g, step])

  const stageRef = useRef<HTMLDivElement>(null)
  const beltRef = useRef<HTMLDivElement>(null)
  const openRef = useRef(false)
  openRef.current = !!open
  /** The belt's motion, outside React: how far it has run, how fast it goes and who holds it. */
  const motion = useRef({ x: 0, v: 0, hover: false, focus: false, drag: false, dragged: false, lastMove: 0 })
  const press = useRef<{ id: number; x: number; y: number; x0: number } | null>(null)

  useEffect(() => {
    const stage = stageRef.current
    const belt = beltRef.current
    if (!stage || !belt) return
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const ready = !!pieces
    const m = motion.current
    const slots = [...belt.querySelectorAll<HTMLElement>('.gw-slot')]
    const lap = slots.length * step
    let last = performance.now()
    let raf = 0

    const place = () => {
      for (let i = 0; i < slots.length; i++) {
        // Each card runs along the row and, past the left end, comes back in beyond the right edge.
        const x = g.from + ((((i * step + m.x) % lap) + lap) % lap)
        const p = (x - g.from) / (g.to - g.from)
        const el = slots[i]
        el.style.transform = `translate3d(${x.toFixed(1)}px,0,0)`
        el.style.opacity = smooth(0, 0.3, p).toFixed(3)
        el.style.setProperty('--dim', (0.35 + 0.65 * smooth(0.02, 0.62, p)).toFixed(3))
        el.style.visibility = p > 1 || p < 0 ? 'hidden' : ''
      }
    }
    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      if (!m.drag) {
        const target = !ready || still || m.hover || m.focus || openRef.current ? 0 : -SPEED
        m.v += (target - m.v) * (1 - Math.exp(-dt * 1.5))
        m.x += m.v * dt
      } else if (now - m.lastMove > 70) {
        m.v *= Math.exp(-dt * 12) // held still: the belt stops under the finger
      }
      if (lap > 0) m.x = ((m.x % lap) + lap) % lap
      place()
      raf = requestAnimationFrame(tick)
    }
    place()
    // Only while the belt is on screen: no work, and no battery, for a part of the page nobody looks at.
    const seen = new IntersectionObserver(([entry]) => {
      cancelAnimationFrame(raf)
      if (entry.isIntersecting) { last = performance.now(); raf = requestAnimationFrame(tick) }
    })
    seen.observe(stage)

    // Sideways scrolling (a trackpad, or Shift with a mouse wheel) throws the belt; plain scrolling still scrolls the page.
    const wheel = (e: WheelEvent) => {
      const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0
      if (!d || !ready) return
      e.preventDefault()
      m.v = clamp(m.v - d * 8, -3000, 3000)
    }
    stage.addEventListener('wheel', wheel, { passive: false })
    return () => {
      cancelAnimationFrame(raf)
      seen.disconnect()
      stage.removeEventListener('wheel', wheel)
    }
  }, [cards, g, step, pieces])

  /** One px of the pointer moves the row about this far (the row is turned away and seen in perspective). */
  const gearing = 1 / COS
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (!pieces || (e.pointerType === 'mouse' && e.button !== 0)) return
    press.current = { id: e.pointerId, x: e.clientX, y: e.clientY, x0: motion.current.x }
  }
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    const p = press.current
    const m = motion.current
    if (!p || p.id !== e.pointerId) return
    const dx = e.clientX - p.x
    if (!m.drag) {
      if (Math.abs(dx) < DRAG_START || Math.abs(dx) < Math.abs(e.clientY - p.y)) return
      m.drag = true
      setHot(null)
      stageRef.current?.setPointerCapture(e.pointerId)
      stageRef.current?.setAttribute('data-drag', '')
    }
    const now = performance.now()
    const x = p.x0 + dx * gearing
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
    m.v = clamp(m.v, -3200, 3200)
    stageRef.current?.removeAttribute('data-drag')
    window.setTimeout(() => { m.dragged = false }, 0)
  }
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!pieces || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight')) return
    e.preventDefault()
    motion.current.v += e.key === 'ArrowLeft' ? 600 : -600
  }

  const show = (index: number, from: HTMLElement, byKeyboard: boolean) => {
    // A card opened with the mouse must not keep the focus afterwards: a focused card holds the belt still.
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
  const lines = t('lp.gw.title').split('\n')

  return (
    <div className="gw" ref={root} data-ready={pieces ? '' : undefined} data-open={open ? '' : undefined}>
      <h2 className="gw-title">{lines.map((line, i) => <span key={i}>{line}</span>)}</h2>
      <div
        ref={stageRef}
        className="gw-stage"
        role="group"
        aria-label={t('lp.marquee')}
        style={{ height: g.stageH, perspective: `${g.persp}px`, ['--card-w' as string]: `${g.cardW}px`, ['--card-h' as string]: `${g.cardH}px` } as CSSProperties}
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
        <div ref={beltRef} className="gw-belt">
          {cards.map((c, i) => {
            const p = c.piece
            // The first lap of real pieces is what a keyboard and a screen reader reach; the repeats are only seen.
            const repeat = !pieces || i >= pieces.length
            const lit = hot === i && !!p?.image
            return (
              <div key={i} className="gw-slot">
                <button
                  type="button"
                  className="gw-card"
                  data-lit={lit || undefined}
                  disabled={!p?.image}
                  tabIndex={repeat ? -1 : 0}
                  aria-hidden={repeat || undefined}
                  aria-label={p ? t('lp.gw.frameAria', { name: nameOf(p) }) : undefined}
                  style={{ background: p?.tone || undefined }}
                  onPointerEnter={() => p && setHot(i)}
                  onPointerLeave={() => setHot((v) => (v === i ? null : v))}
                  onFocus={() => p && setHot(i)}
                  onBlur={() => setHot((v) => (v === i ? null : v))}
                  onClick={(e) => p?.image && show(c.index, e.currentTarget, e.detail === 0)}
                >
                  {p?.image ? <img src={p.image} alt="" draggable={false} decoding="async" className="gw-img" /> : <span className="gw-wait" aria-hidden="true" />}
                  {p && (
                    <span className="gw-card-cap" aria-hidden="true">
                      <span className="gw-card-name">{nameOf(p)}</span>
                      {(p.paper || p.ink) && (
                        <span className="gw-card-meta">
                          {p.inkHex && <i className="gw-ink" style={{ background: p.inkHex }} />}
                          {[p.paper, p.ink].filter(Boolean).join(' · ')}
                        </span>
                      )}
                    </span>
                  )}
                </button>
              </div>
            )
          })}
        </div>
      </div>
      <p className="gw-hint">{t(pieces ? 'lp.gw.caption' : 'lp.gw.loading')}</p>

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
