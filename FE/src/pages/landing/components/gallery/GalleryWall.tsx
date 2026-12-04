import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import Reveal from '../../../../components/ui/Reveal'
import { useT, useTn } from '../../../../i18n'
import { startGallery, useGallery, type GalleryPiece } from '../../../../services/gallery'
import GalleryDetail from './GalleryDetail'
import './gallery.css'

/** The 3D walk brings three.js with it, so it is fetched only when a piece is opened. */
const GalleryFlight = lazy(() => import('./GalleryFlight'))

/*
 * The landing page's gallery: a band of the landing's own tray tiles that moves on its own, like a marquee. On each tile a
 * written sheet lies a little crooked, as if just put down, with what it is and what it is written with underneath
 * (owner 2026-12-04: the picture rail, brass hooks and wooden frames looked fake next to the rest of the page).
 * Pointing at the band (or focusing a tile) stops it and the sheet under the pointer straightens and lifts; a click opens
 * the piece: a short 3D walk through the gallery (`GalleryFlight`), then its detail card (`GalleryDetail`).
 * Every picture comes from the backend (`services/gallery.ts`).
 */

const SPEED = 34 // px per second
const GAP = 14
/** ISO sheets, portrait: the shape of a tile's sheet before its picture is in. */
const SHEET_ASPECT = 0.707
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))
/** Each sheet lies a little crooked, never twice the same way in a row. */
const restTilt = (i: number) => (((i * 37 + 11) % 7) - 3) * 0.55

interface Laid { piece: GalleryPiece | null; index: number; tilt: number }

function webgl(): boolean {
  try {
    const canvas = document.createElement('canvas')
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'))
  } catch {
    return false
  }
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

  // Asked for as soon as the page is up and the browser has a free moment, so the band is ready before it is scrolled to.
  useEffect(() => {
    const idle = window.requestIdleCallback ?? ((cb: () => void) => window.setTimeout(cb, 200))
    idle(() => startGallery())
  }, [])

  const tileW = Math.round(clamp(width * 0.2, 220, 290))
  const pad = Math.round(tileW * 0.12)
  const deskW = tileW - pad * 2
  const deskH = Math.round(tileW * 1.04)

  /** One lap of the band: the pieces, repeated until a lap is wider than the window so the loop has no hole. */
  const lap = useMemo<Laid[]>(() => {
    const lay = (piece: GalleryPiece | null, index: number, i: number): Laid => ({ piece, index, tilt: restTilt(i) })
    if (!pieces) return Array.from({ length: 8 }, (_, i) => lay(null, i, i))
    const out: Laid[] = []
    for (let i = 0; out.length < pieces.length || out.length * (tileW + GAP) < Math.max(width, 900) + tileW * 2; i++) {
      out.push(lay(pieces[i % pieces.length], i % pieces.length, i))
      if (i > 60) break
    }
    return out
  }, [pieces, width, tileW])
  const lapWidth = lap.length * (tileW + GAP)

  const show = (index: number, from: HTMLElement, byKeyboard: boolean) => {
    // A tile opened with the mouse must not keep the focus afterwards: a focused tile holds the band still.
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

  /** The sheet fitted into the tile's desk, whatever its shape. */
  const sheetSize = (aspect: number) => {
    const a = clamp(aspect, 0.4, 2.5)
    const h = Math.min(deskH, deskW / a)
    return { width: Math.round(h * a), height: Math.round(h) }
  }

  const set = (hidden: boolean) => (
    <ul className="gw-set" aria-hidden={hidden || undefined} style={{ gap: GAP, paddingRight: GAP }}>
      {lap.map((f, i) => {
        const p = f.piece
        const lit = !hidden && hot === f.index && !!p?.image
        return (
          <li key={i} className="gw-item" style={{ width: tileW }}>
            <button
              type="button"
              className="gw-tile"
              data-lit={lit || undefined}
              disabled={!p?.image}
              tabIndex={hidden ? -1 : 0}
              aria-label={p ? t('lp.gw.frameAria', { name: nameOf(p) }) : undefined}
              style={{ padding: `${pad}px ${pad}px ${Math.round(pad * 0.85)}px` }}
              onPointerEnter={() => p && setHot(f.index)}
              onPointerLeave={() => setHot((v) => (v === f.index ? null : v))}
              onFocus={() => p && setHot(f.index)}
              onBlur={() => setHot((v) => (v === f.index ? null : v))}
              onClick={(e) => p?.image && show(f.index, e.currentTarget, e.detail === 0)}
            >
              <span className="gw-num vh-mono" aria-hidden="true">{String(f.index + 1).padStart(2, '0')}</span>
              <span className="gw-desk" style={{ height: deskH }}>
                <span className="gw-sheet" style={{ ...sheetSize(p?.aspect ?? SHEET_ASPECT), background: p?.tone || undefined, ['--rest' as string]: `${f.tilt}deg` }}>
                  {p?.image ? <img src={p.image} alt="" draggable={false} decoding="async" className="gw-img" /> : <span className="gw-wait" aria-hidden="true" />}
                </span>
              </span>
              <span className="gw-meta">
                {p ? (
                  <>
                    <span className="gw-name">{nameOf(p)}</span>
                    <span className="gw-mats">
                      {p.inkHex && <i className="gw-ink" style={{ background: p.inkHex }} aria-hidden="true" />}
                      <span>{[p.paper, p.ink].filter(Boolean).join(' · ') || t('lp.gw.showcaseNote')}</span>
                    </span>
                  </>
                ) : (
                  <>
                    <span className="gw-bar" style={{ width: '62%' }} />
                    <span className="gw-bar" style={{ width: '44%' }} />
                  </>
                )}
              </span>
              <span className="gw-go" aria-hidden="true">{t('lp.gw.open')} →</span>
            </button>
          </li>
        )
      })}
    </ul>
  )

  return (
    <div className="gw" ref={root} data-ready={pieces ? '' : undefined} data-open={open ? '' : undefined}>
      <Reveal className="gw-head" dur=".8s">
        <h2 className="gw-title">{t('lp.gw.title')}</h2>
        <p className="gw-lede">{t('lp.gw.lede')}</p>
      </Reveal>
      <div className="gw-stage" role="group" aria-label={t('lp.marquee')}>
        <div className="gw-track" style={{ animationDuration: `${Math.max(20, lapWidth / SPEED).toFixed(1)}s` }}>
          {set(false)}
          {pieces && set(true)}
        </div>
      </div>
      <p className="gw-hint" aria-live="polite">{t(pieces ? 'lp.gw.caption' : 'lp.gw.loading')}</p>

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
