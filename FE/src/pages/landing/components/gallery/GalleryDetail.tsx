import { ArrowDown, ArrowUp, X } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import { ORDER_HREF } from '../../../../constants'
import { useT, useTn } from '../../../../i18n'
import type { GalleryPiece } from '../../../../services/gallery'

/*
 * The detail card of a piece of the gallery wall, as an endless slider: the facts on the left (paper, pen, ink, writing
 * style, sheet), the picture on the right. The wheel, a swipe, the arrow keys or the two buttons move to the next piece;
 * the scroll is eased, snaps to a piece and the two columns move together, the picture with a little parallax.
 * It opens on the piece that was clicked, out of the white the 3D walk ends on.
 */

const CONFIG = { SCROLL_SPEED: 0.75, LERP: 0.08, BUFFER: 2, MAX_VELOCITY: 150, SNAP_MS: 500 }
const mod = (i: number, n: number) => ((i % n) + n) % n

export default function GalleryDetail({ pieces, index, onClose }: { pieces: GalleryPiece[]; index: number; onClose: () => void }) {
  const t = useT()
  const tn = useTn()
  const root = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const info = useRef<HTMLDivElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const slides = useRef(new Map<number, HTMLDivElement>())
  const cards = useRef(new Map<number, HTMLDivElement>())
  const [range, setRange] = useState({ min: -CONFIG.BUFFER, max: CONFIG.BUFFER })
  const [at, setAt] = useState(0)
  const go = useRef<(by: number) => void>(() => undefined)
  const closeIt = useRef(onClose)
  closeIt.current = onClose
  const count = pieces.length

  useEffect(() => {
    const host = root.current
    const stageNode = stage.current
    const infoNode = info.current
    if (!host || !stageNode || !infoNode) return
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    closeButton.current?.focus({ preventScroll: true })
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches

    const s = { current: 0, target: 0, dragging: false, snapping: false, snap: { time: 0, from: 0, to: 0 }, lastScroll: 0, drag: { y: 0, from: 0 }, slideH: 1, infoH: 1 }
    const measure = () => { s.slideH = Math.max(1, stageNode.clientHeight); s.infoH = Math.max(1, infoNode.clientHeight) }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(stageNode)
    observer.observe(infoNode)

    const snapTo = (slot: number) => {
      s.snapping = true
      s.snap = { time: performance.now(), from: s.target, to: -slot * s.slideH }
    }
    go.current = (by) => snapTo(Math.round(-s.target / s.slideH) + by)

    let rendered = { min: -CONFIG.BUFFER, max: CONFIG.BUFFER }
    let shown = 0
    let raf = 0
    const frame = (now: number) => {
      raf = requestAnimationFrame(frame)
      if (!s.snapping && !s.dragging && now - s.lastScroll > 100) {
        const slot = Math.round(-s.target / s.slideH)
        if (Math.abs(s.target + slot * s.slideH) > 1) snapTo(slot)
      }
      if (s.snapping) {
        const p = Math.min((now - s.snap.time) / CONFIG.SNAP_MS, 1)
        s.target = s.snap.from + (s.snap.to - s.snap.from) * (1 - Math.pow(1 - p, 3))
        if (p >= 1) s.snapping = false
      }
      s.current = still ? s.target : s.current + (s.target - s.current) * CONFIG.LERP
      const ratio = s.infoH / s.slideH
      slides.current.forEach((el, i) => {
        const y = i * s.slideH + s.current
        el.style.transform = `translate3d(0,${y.toFixed(2)}px,0)`
        const picture = el.firstElementChild as HTMLElement | null
        if (picture) picture.style.transform = `translate3d(0,${(-y * 0.07).toFixed(2)}px,0)`
      })
      cards.current.forEach((el, i) => {
        const y = i * s.infoH + s.current * ratio
        el.style.transform = `translate3d(0,${y.toFixed(2)}px,0)`
        el.style.opacity = String(Math.max(0, 1 - Math.abs(y) / (s.infoH * 0.6)))
      })
      const slot = Math.round(-s.target / s.slideH)
      if (slot - CONFIG.BUFFER !== rendered.min) {
        rendered = { min: slot - CONFIG.BUFFER, max: slot + CONFIG.BUFFER }
        setRange(rendered)
      }
      if (slot !== shown) { shown = slot; setAt(slot) }
    }
    raf = requestAnimationFrame(frame)

    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      s.snapping = false
      s.lastScroll = performance.now()
      s.target -= Math.max(-CONFIG.MAX_VELOCITY, Math.min(CONFIG.MAX_VELOCITY, e.deltaY * CONFIG.SCROLL_SPEED))
    }
    const onTouchStart = (e: TouchEvent) => {
      if ((e.target as HTMLElement).closest('button, a')) return
      s.dragging = true
      s.snapping = false
      s.drag = { y: e.touches[0].clientY, from: s.target }
      s.lastScroll = performance.now()
    }
    const onTouchMove = (e: TouchEvent) => {
      if (!s.dragging) return
      e.preventDefault()
      s.target = s.drag.from + (e.touches[0].clientY - s.drag.y) * 1.5
      s.current = s.target
      s.lastScroll = performance.now()
    }
    const onTouchEnd = () => { s.dragging = false }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); closeIt.current(); return }
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight' || e.key === 'PageDown') { e.preventDefault(); go.current(1) }
      else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); go.current(-1) }
      else if (e.key === 'Tab') {
        // Keep the focus inside the card.
        const nodes = [...host.querySelectorAll<HTMLElement>('button, a[href]')].filter((n) => n.getClientRects().length)
        const first = nodes[0], last = nodes[nodes.length - 1]
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus() }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus() }
      }
    }
    host.addEventListener('wheel', onWheel, { passive: false })
    host.addEventListener('touchstart', onTouchStart, { passive: true })
    host.addEventListener('touchmove', onTouchMove, { passive: false })
    host.addEventListener('touchend', onTouchEnd)
    host.addEventListener('keydown', onKey)
    return () => {
      cancelAnimationFrame(raf)
      observer.disconnect()
      host.removeEventListener('wheel', onWheel)
      host.removeEventListener('touchstart', onTouchStart)
      host.removeEventListener('touchmove', onTouchMove)
      host.removeEventListener('touchend', onTouchEnd)
      host.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [])

  const slots: number[] = []
  for (let i = range.min; i <= range.max; i++) slots.push(i)
  const pieceAt = (slot: number) => pieces[mod(index + slot, count)]
  const nameOf = (p: GalleryPiece) => (p.source === 'sample' ? tn(p.title) : p.title)
  const shownPiece = pieceAt(at)
  const two = (n: number) => String(n).padStart(2, '0')

  const facts = (p: GalleryPiece) => ([
    ['lp.gw.paper', p.paper, null],
    ['lp.gw.pen', p.pen, null],
    ['lp.gw.ink', p.ink, p.inkHex],
    ['lp.gw.style', p.style, null],
    ['lp.gw.size', p.size, null],
  ] as const).filter((row) => !!row[1])

  return (
    <div className="gd" ref={root} role="dialog" aria-modal="true" aria-label={t('lp.gw.detailAria', { name: nameOf(shownPiece) })}>
      <div className="gd-body">
        <div className="gd-side">
          <p className="gd-eyebrow">{t('lp.gw.eyebrow')}</p>
          <div className="gd-info" ref={info} aria-live="polite">
            {slots.map((slot) => {
              const p = pieceAt(slot)
              const rows = facts(p)
              return (
                <div
                  key={slot}
                  className="gd-card"
                  aria-hidden={slot !== at || undefined}
                  ref={(el) => { if (el) cards.current.set(slot, el); else cards.current.delete(slot) }}
                >
                  <p className="gd-num">{two(mod(index + slot, count) + 1)} / {two(count)}</p>
                  <h2 className="gd-title">{nameOf(p)}</h2>
                  {p.description && <p className="gd-desc">{p.description}</p>}
                  {rows.length > 0 && (
                    <dl className="gd-facts">
                      {rows.map(([key, value, hex]) => (
                        <div key={key} className="gd-fact">
                          <dt>{t(key)}</dt>
                          <dd>{hex && <i className="gd-dot" style={{ background: hex }} aria-hidden="true" />}{value}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                  <p className="gd-note">{t(p.source === 'sample' ? 'lp.gw.sampleNote' : 'lp.gw.showcaseNote')}</p>
                </div>
              )
            })}
          </div>
          <div className="gd-actions">
            <a href={ORDER_HREF} className="gd-order" onClick={() => onClose()}>{t('lp.gw.order')}</a>
            {count > 1 && (
              <div className="gd-steps">
                <button type="button" className="gd-step" aria-label={t('lp.gw.prev')} title={t('lp.gw.prev')} onClick={() => go.current(-1)}><ArrowUp size={18} aria-hidden /></button>
                <button type="button" className="gd-step" aria-label={t('lp.gw.next')} title={t('lp.gw.next')} onClick={() => go.current(1)}><ArrowDown size={18} aria-hidden /></button>
              </div>
            )}
          </div>
        </div>
        <div className="gd-stage" ref={stage}>
          {slots.map((slot) => {
            const p = pieceAt(slot)
            return (
              <div key={slot} className="gd-slide" ref={(el) => { if (el) slides.current.set(slot, el); else slides.current.delete(slot) }}>
                <div className="gd-picture">
                  {p.image && <img src={p.image} alt={slot === at ? nameOf(p) : ''} draggable={false} style={{ aspectRatio: String(p.aspect), width: `min(100cqw, calc(100cqh * ${p.aspect}))` }} />}
                </div>
              </div>
            )
          })}
        </div>
      </div>
      <button ref={closeButton} type="button" className="gd-close" onClick={onClose}>{t('lp.gw.close')}<X size={16} aria-hidden /></button>
      <div className="gd-flash" aria-hidden="true" />
    </div>
  )
}
