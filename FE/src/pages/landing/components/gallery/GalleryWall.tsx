import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useT, useTn } from '../../../../i18n'
import { startGallery, useGallery, type GalleryPiece } from '../../../../services/gallery'
import FrameArt, { BRASS, BRASS_SIDE, shapeOf, type FrameStyle, type Shape } from './FrameArt'
import GalleryDetail from './GalleryDetail'
import './gallery.css'

/** The 3D walk brings three.js with it, so it is fetched only when a frame is opened. */
const GalleryFlight = lazy(() => import('./GalleryFlight'))

/*
 * The landing page's gallery wall: framed pieces hanging from a picture rail that moves on its own, like a marquee.
 * Pointing at the wall (or focusing a frame) stops it and lights the frame under the pointer; a click opens the piece:
 * a short 3D walk through the gallery (`GalleryFlight`), then its detail card (`GalleryDetail`).
 * Every picture comes from the backend (`services/gallery.ts`).
 */

const GAP = 0.34
const SPEED = 38 // px per second
const FRAMES: FrameStyle[] = ['black', 'oak', 'white']
const DROPS = [0.04, 0.14, -0.02, 0.18, 0.07, 0, 0.11, 0.03]
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))
/** Real walls are never perfect: each frame rests a little crooked. */
const restTilt = (i: number) => (((i * 37 + 11) % 7) - 3) * 0.5

interface Hung { piece: GalleryPiece | null; index: number; shape: Shape; drop: number; tilt: number }

function webgl(): boolean {
  try {
    const canvas = document.createElement('canvas')
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'))
  } catch {
    return false
  }
}

function Hook({ x, railTop, railT, pivotY }: { x: number; railTop: number; railT: number; pivotY: number }) {
  const plate = clamp(railT * 0.36, 3, 6)
  return (
    <span aria-hidden="true" className="gw-abs" style={{ left: x - plate, top: railTop - 3, width: plate * 2, height: pivotY - railTop + 6 }}>
      <span className="gw-abs" style={{ left: 0, right: 0, top: 0, borderRadius: 999, height: 4, background: BRASS, boxShadow: '0 1px 1px color-mix(in oklab, black 30%, transparent)' }} />
      <span className="gw-abs" style={{ top: 3, borderRadius: '0 0 1px 1px', left: plate * 0.5, width: plate, bottom: 5, background: BRASS_SIDE, boxShadow: '1px 1px 1.5px color-mix(in oklab, black 28%, transparent)' }} />
      <svg aria-hidden="true" className="gw-abs" width={plate * 2} height={7} style={{ bottom: 0, left: 0, overflow: 'visible', color: 'color-mix(in oklab, darkgoldenrod 80%, black)' }}>
        <path d={`M${plate * 0.62},0 Q${plate * 0.62},6.2 ${plate},6.2 Q${plate * 1.38},6.2 ${plate * 1.38},2.4`} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      </svg>
    </span>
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

  // Asked for as soon as the page is up and the browser has a free moment, so the wall is ready before it is scrolled to.
  useEffect(() => {
    const idle = window.requestIdleCallback ?? ((cb: () => void) => window.setTimeout(cb, 200))
    idle(() => startGallery())
  }, [])

  const unit = clamp(width * 0.105, 96, 150)
  const railTop = 6
  const railT = Math.round(clamp(unit * 0.11, 9, 16))
  const pivotY = railTop + railT + Math.round(unit * 0.045) + 2

  /** One lap of the wall: the pieces, repeated until a lap is wider than the window so the loop has no hole. */
  const lap = useMemo<Hung[]>(() => {
    const hang = (piece: GalleryPiece | null, index: number, i: number): Hung => ({
      piece, index, shape: shapeOf(piece?.aspect ?? (i % 3 === 1 ? 1.35 : 0.72), FRAMES[i % FRAMES.length], i % 3 !== 2),
      drop: DROPS[i % DROPS.length], tilt: restTilt(i),
    })
    if (!pieces) return Array.from({ length: 8 }, (_, i) => hang(null, i, i))
    const out: Hung[] = []
    let total = 0
    for (let i = 0; out.length < pieces.length || total < Math.max(width, 900) + unit * 2; i++) {
      const item = hang(pieces[i % pieces.length], i % pieces.length, i)
      out.push(item)
      total += (item.shape.w + GAP) * unit
      if (i > 60) break
    }
    return out
  }, [pieces, width, unit])

  const maxH = lap.reduce((m, f) => Math.max(m, f.shape.h), 0) * unit
  const centre = pivotY + unit * 0.22 + maxH / 2
  const topOf = (f: Hung) => Math.round(Math.max(pivotY + unit * 0.08, centre - (f.shape.h * unit) / 2 + f.drop * unit))
  const stageH = Math.round(lap.reduce((m, f) => Math.max(m, topOf(f) + f.shape.h * unit), pivotY) + 44)
  const lapWidth = lap.reduce((sum, f) => sum + (f.shape.w + GAP) * unit, 0)

  const show = (index: number, from: HTMLElement, byKeyboard: boolean) => {
    // A frame opened with the mouse must not keep the focus afterwards: a focused frame holds the wall still.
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
  const current = hot !== null && pieces ? pieces[hot] : null

  const set = (hidden: boolean) => (
    <ul className="gw-set" aria-hidden={hidden || undefined} style={{ gap: GAP * unit, paddingRight: GAP * unit }}>
      {lap.map((f, i) => {
        const w = f.shape.w * unit
        const h = f.shape.h * unit
        const top = topOf(f)
        const ringY = top + h * 0.07
        const lit = !hidden && hot === f.index && !!f.piece?.image
        return (
          <li key={i} className="gw-hang" style={{ width: w, height: stageH }}>
            <Hook x={w / 2} railTop={railTop} railT={railT} pivotY={pivotY} />
            <span
              className="gw-swing"
              style={{ width: w, transformOrigin: `${w / 2}px ${pivotY + 1}px`, ['--rest' as string]: `${f.tilt}deg`, animationDuration: `${5.2 + (i % 5) * 0.7}s`, animationDelay: `${-(i % 7) * 0.6}s` }}
            >
              <svg aria-hidden="true" className="gw-abs gw-wire" width={Math.max(1, w)} height={Math.max(1, ringY)}>
                {[w * 0.2, w * 0.8].map((rx) => (
                  <g key={rx}>
                    <line x1={w / 2 + 0.7} y1={pivotY + 1.8} x2={rx + 0.7} y2={ringY + 0.8} stroke="black" strokeOpacity="0.14" strokeWidth="1.4" />
                    <line x1={w / 2} y1={pivotY + 1} x2={rx} y2={ringY} stroke="currentColor" strokeOpacity="0.6" strokeWidth="1" />
                    <line x1={w / 2 - 0.3} y1={pivotY + 1} x2={rx - 0.3} y2={ringY} stroke="white" strokeOpacity="0.35" strokeWidth="0.4" />
                  </g>
                ))}
              </svg>
              <span className="gw-abs gw-shadow" aria-hidden="true" style={{ left: 0, top, width: w, height: h, filter: `blur(${Math.max(3, unit * 0.05).toFixed(1)}px)` }} />
              <span className="gw-abs gw-wash" aria-hidden="true" style={{ left: -w * 0.5, width: w * 2, top: top - h * 0.5, height: h * 1.75 }} />
              <button
                type="button"
                className="gw-frame"
                data-lit={lit || undefined}
                disabled={!f.piece?.image}
                tabIndex={hidden ? -1 : 0}
                aria-label={f.piece ? t('lp.gw.frameAria', { name: f.piece.source === 'sample' ? tn(f.piece.title) : f.piece.title }) : undefined}
                style={{ left: 0, top, width: w, height: h }}
                onPointerEnter={() => f.piece && setHot(f.index)}
                onPointerLeave={() => setHot((v) => (v === f.index ? null : v))}
                onFocus={() => f.piece && setHot(f.index)}
                onBlur={() => setHot((v) => (v === f.index ? null : v))}
                onClick={(e) => f.piece?.image && show(f.index, e.currentTarget, e.detail === 0)}
              >
                <span className="gw-tilt">
                  <FrameArt image={f.piece?.image ?? null} tone={f.piece?.tone ?? null} shape={f.shape} unit={unit} />
                </span>
              </button>
            </span>
          </li>
        )
      })}
    </ul>
  )

  return (
    <div className="gw" ref={root} data-ready={pieces ? '' : undefined} data-open={open ? '' : undefined} role="group" aria-label={t('lp.marquee')}>
      <div className="gw-stage" style={{ height: stageH }}>
        <div aria-hidden="true" className="gw-rail" style={{ top: railTop, height: railT }}>
          <i className="gw-rail-shadow" /><i className="gw-rail-body" /><i className="gw-rail-groove" /><i className="gw-rail-shine" />
        </div>
        <div className="gw-track" style={{ animationDuration: `${Math.max(20, lapWidth / SPEED).toFixed(1)}s` }}>
          {set(false)}
          {pieces && set(true)}
        </div>
      </div>
      <div className="gw-caption" aria-live="polite">
        {current ? (
          <>
            <p className="gw-caption-title">{current.source === 'sample' ? tn(current.title) : current.title}</p>
            <p className="gw-caption-sub">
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
