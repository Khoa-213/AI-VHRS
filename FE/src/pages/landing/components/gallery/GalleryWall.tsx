import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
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
 * too stiff; it should feel made by hand). The line moves on its own, like a marquee; each sheet sways a little.
 * Pointing at the line (or focusing a sheet) stops it and the sheet under the pointer straightens and lifts; a click opens
 * the piece: a short 3D walk through the gallery (`GalleryFlight`), then its detail card (`GalleryDetail`).
 * Every picture comes from the backend (`services/gallery.ts`).
 */

const SPEED = 34 // px per second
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
        const top = pinY + 6
        const xs = f.pegs.map((x) => left + x)
        // The twine runs from one gap to the next, pulled down where the pegs hold the sheet's weight.
        const path = xs.length === 1
          ? `M0 ${LINE_Y} C${xs[0] * 0.45} ${LINE_Y} ${xs[0] * 0.75} ${pinY} ${xs[0]} ${pinY} C${xs[0] + (f.slot - xs[0]) * 0.25} ${pinY} ${xs[0] + (f.slot - xs[0]) * 0.55} ${LINE_Y} ${f.slot} ${LINE_Y}`
          : `M0 ${LINE_Y} C${xs[0] * 0.45} ${LINE_Y} ${xs[0] * 0.75} ${pinY} ${xs[0]} ${pinY} Q${(xs[0] + xs[1]) / 2} ${pinY + 1.5} ${xs[1]} ${pinY - 0.5} C${xs[1] + (f.slot - xs[1]) * 0.25} ${pinY - 0.5} ${xs[1] + (f.slot - xs[1]) * 0.55} ${LINE_Y} ${f.slot} ${LINE_Y}`
        const lit = !hidden && hot === f.index && !!p?.image
        return (
          <li key={i} className="gw-hang" style={{ width: f.slot, height: stageH }}>
            <svg className="gw-twine" aria-hidden="true" width={f.slot} height={pinY + 8}>
              <path d={path} className="gw-twine-shadow" />
              <path d={path} className="gw-twine-body" />
              <path d={path} className="gw-twine-twist" />
            </svg>
            <span
              className="gw-swing"
              data-lit={lit || undefined}
              style={{
                left, top: pinY, width: f.w,
                transformOrigin: `${f.w / 2}px 0px`,
                ['--rest' as string]: `${f.tilt.toFixed(2)}deg`,
                ['--sway' as string]: `${f.pegs.length === 1 ? 1.4 : 0.35}deg`,
                animationDuration: `${4.6 + (i % 5) * 0.8}s`,
                animationDelay: `${-(i % 7) * 0.7}s`,
              }}
            >
              <button
                type="button"
                className="gw-sheet"
                data-lit={lit || undefined}
                disabled={!p?.image}
                tabIndex={hidden ? -1 : 0}
                aria-label={p ? t('lp.gw.frameAria', { name: nameOf(p) }) : undefined}
                style={{ top: top - pinY, width: f.w, height: f.h, background: p?.tone || undefined }}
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
      <div className="gw-stage" style={{ height: stageH }}>
        <div className="gw-track" style={{ animationDuration: `${Math.max(20, lapWidth / SPEED).toFixed(1)}s` }}>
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
