import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowRight, ArrowSquareOut, Sparkle, X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { turn } from '../../utils/orientPhoto'
import './paper-lightbox.css'

const OPEN_MS = 780
const CLOSE_MS = 420
const STAGGER_MS = 130
const EASE_OPEN = 'cubic-bezier(.33,.95,.35,1)'
const EASE_CLOSE = 'cubic-bezier(.55,0,.75,.2)'
const TILT_DEG = 4
const GAP = 72              // room between two sheets, where the arrow sits
const NARROW = 700          // below this width two sheets stack

const reducedMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

/** One sheet shown large: a picture, or a customer's photo turned and cut as the order uses it. */
export interface LightboxSheet {
  key: string
  alt: string
  /** Said under the sheet. */
  label?: string
  /** The element it flies out of and back into. */
  from: HTMLElement | null
  /** Width over height of what is shown. */
  aspect: number
  src: string
  /** A photo drawn as the order uses it: its natural size, turn and the part kept ([x, y, w, h] after the turn). */
  photo?: { w: number; h: number; rotation: number; box: [number, number, number, number] }
  /** A link to the full picture, opened in a new tab. */
  href?: string
  /** Leaning while it flies: degrees round the screen's axis. */
  tilt?: number
}

/** Where the element is, as a move and a scale of the sheet (both measured on screen). */
function fromThumb(thumb: HTMLElement | null, sheet: HTMLElement) {
  if (!thumb?.isConnected) return null
  const f = thumb.getBoundingClientRect()
  const t = sheet.getBoundingClientRect()
  if (!f.width || !t.width) return null
  // An element scrolled out of view: the sheet does not fly off the screen to reach it.
  const seenY = Math.min(f.bottom, window.innerHeight) - Math.max(f.top, 0)
  const seenX = Math.min(f.right, window.innerWidth) - Math.max(f.left, 0)
  if (seenX <= 0 || seenY <= 0) return null
  return {
    dx: f.left + f.width / 2 - (t.left + t.width / 2),
    dy: f.top + f.height / 2 - (t.top + t.height / 2),
    s: Math.max(0.04, Math.min(f.width / t.width, f.height / t.height)),
  }
}

/** The size of each sheet on this screen: side by side, or one above the other on a narrow screen. */
function fit(sheets: LightboxSheet[], vw: number, vh: number) {
  const n = sheets.length
  const stack = n > 1 && vw < NARROW
  const boxW = stack ? vw * 0.9 : (Math.min(vw * 0.92, n > 1 ? 1400 : 1100) - (n - 1) * GAP) / n
  const boxH = stack ? (vh - 190) / n - 20 : vh - (n > 1 ? 190 : 150)
  return {
    stack,
    sizes: sheets.map((s) => {
      const w = Math.min(boxW, boxH * s.aspect)
      return { w: Math.round(w), h: Math.round(w / s.aspect) }
    }),
  }
}

/**
 * Pictures opened large, like sheets of paper taken from the desk: each flies out of where it was, lifts towards the
 * viewer with a slight tilt, settles flat, and a glint of light runs over it. Two sheets (a photo and its sketch) land
 * side by side, one a beat after the other, and a small arrow pops up between them; the sheet under the pointer comes
 * forward and the other one dims. With a mouse they lean a little after the pointer, as sheets held in the hand.
 * Closing lays them back where they came from. Esc, a click anywhere or the close button close it.
 * With reduced motion they only fade.
 */
export default function PaperLightbox({ sheets, onClose }: { sheets: LightboxSheet[]; onClose: () => void }) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)
  const refs = useRef<(HTMLElement | null)[]>([])
  const [phase, setPhase] = useState<'opening' | 'open' | 'closing'>('opening')
  const [view, setView] = useState(() => [window.innerWidth, window.innerHeight])
  const closing = useRef(false)
  const done = useRef(onClose)
  useEffect(() => { done.current = onClose })

  useEffect(() => {
    const on = () => setView([window.innerWidth, window.innerHeight])
    window.addEventListener('resize', on)
    return () => window.removeEventListener('resize', on)
  }, [])
  const { stack, sizes } = fit(sheets, view[0], view[1])

  useEffect(() => {
    const d = dialog.current
    if (!d) return
    d.showModal()
    const still = reducedMotion()
    const anims = sheets.map((s, i) => {
      const el = refs.current[i]
      if (!el) return null
      const at = still ? null : fromThumb(s.from, el)
      const tilt = s.tilt ?? -1.6
      return el.animate(
        at
          ? [
              { transform: `translate(${at.dx}px, ${at.dy}px) scale(${at.s})`, boxShadow: '0 2px 6px rgba(0,0,0,.25)', opacity: 1 },
              {
                transform: `translate(${at.dx * 0.18}px, ${at.dy * 0.18 - 28}px) scale(1.04) rotateX(12deg) rotateZ(${tilt}deg)`,
                boxShadow: '0 60px 90px rgba(0,0,0,.45)',
                offset: 0.58,
              },
              { transform: 'none', boxShadow: '0 30px 70px rgba(0,0,0,.4)', opacity: 1 },
            ]
          : [{ opacity: 0, transform: still ? 'none' : 'scale(.94)' }, { opacity: 1, transform: 'none' }],
        { duration: still ? 180 : OPEN_MS, delay: still ? 0 : i * STAGGER_MS, easing: EASE_OPEN, fill: 'backwards' },
      )
    })
    const last = anims.filter(Boolean).pop()
    if (last) last.onfinish = () => setPhase('open')
    else setPhase('open')
    return () => {
      anims.forEach((a) => a?.cancel())
      if (d.open) d.close()
    }
    // Opened once; where the sheets come from is read when it opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const close = () => {
    const d = dialog.current
    if (closing.current || !d) return
    closing.current = true
    setPhase('closing')
    const still = reducedMotion()
    const anims = sheets.map((s, i) => {
      const el = refs.current[i]
      if (!el) return null
      el.style.transform = ''
      const at = still ? null : fromThumb(s.from, el)
      return el.animate(
        at
          ? [
              { transform: 'none', opacity: 1 },
              { transform: `translate(${at.dx * 0.5}px, ${at.dy * 0.5 - 14}px) scale(${(1 + at.s) / 2}) rotateX(8deg) rotateZ(${-(s.tilt ?? -1.6) * 0.6}deg)`, offset: 0.45 },
              { transform: `translate(${at.dx}px, ${at.dy}px) scale(${at.s})`, opacity: 1 },
            ]
          : [{ opacity: 1, transform: 'none' }, { opacity: 0, transform: still ? 'none' : 'scale(.96)' }],
        { duration: still ? 140 : CLOSE_MS, delay: still ? 0 : (sheets.length - 1 - i) * 60, easing: EASE_CLOSE, fill: 'forwards' },
      )
    })
    let left = anims.filter(Boolean).length
    const finish = () => {
      d.close()
      done.current()
    }
    if (!left) return finish()
    anims.forEach((a) => {
      if (a) a.onfinish = () => { if (--left === 0) finish() }
    })
  }

  // Sheets held in the hand: they lean a little after the mouse once they have settled.
  const lean = (e: React.PointerEvent) => {
    if (phase !== 'open' || e.pointerType !== 'mouse' || reducedMotion()) return
    const nx = (e.clientX / window.innerWidth) * 2 - 1
    const ny = (e.clientY / window.innerHeight) * 2 - 1
    const tf = `rotateY(${(nx * TILT_DEG).toFixed(2)}deg) rotateX(${(-ny * TILT_DEG).toFixed(2)}deg)`
    refs.current.forEach((el) => { if (el) el.style.transform = tf })
  }
  const unlean = () => {
    if (phase === 'open') refs.current.forEach((el) => { if (el) el.style.transform = '' })
  }

  const links = sheets.filter((s) => s.href)
  const two = sheets.length > 1
  return (
    <dialog
      ref={dialog}
      className={`plb plb--${phase}${two ? ' plb--pair' : ''}${stack ? ' plb--stack' : ''}`}
      aria-label={sheets.map((s) => s.label ?? s.alt).join(', ')}
      onCancel={(e) => { e.preventDefault(); close() }}
      onClick={close}
      onPointerMove={lean}
      onPointerLeave={unlean}
    >
      <div className="plb-bar" onClick={(e) => e.stopPropagation()}>
        {links.map((s) => (
          <a key={s.key} className="plb-btn" href={s.href} target="_blank" rel="noreferrer" title={t('wk.openImage')} aria-label={t('wk.openImage')}>
            <ArrowSquareOut size={20} aria-hidden="true" />
          </a>
        ))}
        <button type="button" className="plb-btn" aria-label={t('lb.close')} title={t('lb.close')} onClick={close}>
          <X size={20} aria-hidden="true" />
        </button>
      </div>
      <div className="plb-stage">
        {sheets.map((s, i) => (
          <figure key={s.key} className="plb-item" style={{ ['--i' as string]: i, order: i * 2 }}>
            <span ref={(el) => { refs.current[i] = el }} className="plb-sheet" style={{ width: sizes[i].w, height: sizes[i].h }}>
              {s.photo ? (
                <svg viewBox={s.photo.box.join(' ')} width={sizes[i].w} height={sizes[i].h} role="img" aria-label={s.alt} preserveAspectRatio="xMidYMid meet">
                  <image href={s.src} width={s.photo.w} height={s.photo.h} transform={turn(s.photo.rotation, s.photo.w, s.photo.h)} />
                </svg>
              ) : (
                <img src={s.src} alt={s.alt} width={sizes[i].w} height={sizes[i].h} draggable={false} />
              )}
              <span className="plb-glint" aria-hidden="true" />
            </span>
            {s.label && <figcaption className="plb-caption">{s.label}</figcaption>}
          </figure>
        ))}
        {two && (
          <span className="plb-arrow" aria-hidden="true" style={{ order: 1, [stack ? 'height' : 'width']: stack ? 28 : GAP }}>
            <Sparkle className="plb-spark" size={14} weight="fill" />
            {stack ? <ArrowDown size={22} weight="bold" /> : <ArrowRight size={22} weight="bold" />}
          </span>
        )}
      </div>
      <p className="plb-hint" aria-hidden="true">{t('lb.hint')}</p>
    </dialog>
  )
}
