import { useEffect, useRef, useState } from 'react'
import { ArrowSquareOut, X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import './paper-lightbox.css'

const OPEN_MS = 780
const CLOSE_MS = 420
const EASE_OPEN = 'cubic-bezier(.33,.95,.35,1)'
const EASE_CLOSE = 'cubic-bezier(.55,0,.75,.2)'
const TILT_DEG = 4

const reducedMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

/** Where the small picture is, as a move and a scale of the large one (both measured on screen). */
function fromThumb(thumb: HTMLElement | null, sheet: HTMLElement) {
  if (!thumb?.isConnected) return null
  const f = thumb.getBoundingClientRect()
  const t = sheet.getBoundingClientRect()
  if (!f.width || !t.width) return null
  // A thumbnail scrolled out of view: the sheet does not fly off the screen to reach it.
  const seenY = Math.min(f.bottom, window.innerHeight) - Math.max(f.top, 0)
  const seenX = Math.min(f.right, window.innerWidth) - Math.max(f.left, 0)
  if (seenX <= 0 || seenY <= 0) return null
  return {
    dx: f.left + f.width / 2 - (t.left + t.width / 2),
    dy: f.top + f.height / 2 - (t.top + t.height / 2),
    s: f.width / t.width,
  }
}

/**
 * A sketch picture opened large, like a sheet of paper taken from the desk: it flies out of the small picture, lifts
 * towards the viewer with a slight tilt, settles flat in the middle, and a glint of light runs over it. With a mouse it
 * leans a little after the pointer, as a sheet held in the hand. Closing lays it back where it came from.
 * Esc, a click anywhere or the close button close it. With reduced motion it only fades.
 */
export default function PaperLightbox({ src, alt, caption, from, href, onClose }: {
  src: string
  alt: string
  caption?: string
  /** The small picture it opens from and goes back to. */
  from: HTMLElement | null
  /** A link to the full picture, opened in a new tab. */
  href?: string
  onClose: () => void
}) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)
  const sheet = useRef<HTMLElement>(null)
  const [phase, setPhase] = useState<'opening' | 'open' | 'closing'>('opening')
  const closing = useRef(false)
  const done = useRef(onClose)
  useEffect(() => { done.current = onClose })

  useEffect(() => {
    const d = dialog.current
    const el = sheet.current
    if (!d || !el) return
    d.showModal()
    let anim: Animation | null = null
    const play = () => {
      const still = reducedMotion()
      const at = still ? null : fromThumb(from, el)
      anim = el.animate(
        at
          ? [
              { transform: `translate(${at.dx}px, ${at.dy}px) scale(${at.s})`, boxShadow: '0 2px 6px rgba(0,0,0,.25)', opacity: 1 },
              {
                transform: `translate(${at.dx * 0.18}px, ${at.dy * 0.18 - 28}px) scale(${1.04}) rotateX(12deg) rotateZ(-1.6deg)`,
                boxShadow: '0 60px 90px rgba(0,0,0,.45)',
                offset: 0.58,
              },
              { transform: 'none', boxShadow: '0 30px 70px rgba(0,0,0,.4)', opacity: 1 },
            ]
          : [{ opacity: 0, transform: still ? 'none' : 'scale(.94)' }, { opacity: 1, transform: 'none' }],
        { duration: still ? 180 : OPEN_MS, easing: EASE_OPEN },
      )
      anim.onfinish = () => setPhase('open')
    }
    // Measured once the picture has its size; a picture already in the cache has it now.
    const img = el.querySelector('img')
    if (img && !img.complete) img.addEventListener('load', play, { once: true })
    else play()
    return () => {
      anim?.cancel()
      img?.removeEventListener('load', play)
      if (d.open) d.close()
    }
    // Opened once; `from` is read when it opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const close = () => {
    const d = dialog.current
    const el = sheet.current
    if (closing.current || !d || !el) return
    closing.current = true
    setPhase('closing')
    el.style.transform = ''
    const still = reducedMotion()
    const at = still ? null : fromThumb(from, el)
    const anim = el.animate(
      at
        ? [
            { transform: 'none', opacity: 1 },
            { transform: `translate(${at.dx * 0.5}px, ${at.dy * 0.5 - 14}px) scale(${(1 + at.s) / 2}) rotateX(8deg) rotateZ(1deg)`, offset: 0.45 },
            { transform: `translate(${at.dx}px, ${at.dy}px) scale(${at.s})`, opacity: 1 },
          ]
        : [{ opacity: 1, transform: 'none' }, { opacity: 0, transform: still ? 'none' : 'scale(.96)' }],
      { duration: still ? 140 : CLOSE_MS, easing: EASE_CLOSE, fill: 'forwards' },
    )
    anim.onfinish = () => {
      d.close()
      done.current()
    }
  }

  // A sheet held in the hand: it leans a little after the mouse once it has settled.
  const lean = (e: React.PointerEvent) => {
    const el = sheet.current
    if (!el || phase !== 'open' || e.pointerType !== 'mouse' || reducedMotion()) return
    const nx = (e.clientX / window.innerWidth) * 2 - 1
    const ny = (e.clientY / window.innerHeight) * 2 - 1
    el.style.transform = `rotateY(${(nx * TILT_DEG).toFixed(2)}deg) rotateX(${(-ny * TILT_DEG).toFixed(2)}deg)`
  }

  return (
    <dialog
      ref={dialog}
      className={`plb plb--${phase}`}
      aria-label={caption ?? alt}
      onCancel={(e) => { e.preventDefault(); close() }}
      onClick={close}
      onPointerMove={lean}
      onPointerLeave={() => { if (sheet.current && phase === 'open') sheet.current.style.transform = '' }}
    >
      <div className="plb-bar" onClick={(e) => e.stopPropagation()}>
        {href && (
          <a className="plb-btn" href={href} target="_blank" rel="noreferrer" title={t('wk.openImage')} aria-label={t('wk.openImage')}>
            <ArrowSquareOut size={20} aria-hidden="true" />
          </a>
        )}
        <button type="button" className="plb-btn" aria-label={t('lb.close')} title={t('lb.close')} onClick={close}>
          <X size={20} aria-hidden="true" />
        </button>
      </div>
      <figure className="plb-stage">
        <span ref={sheet} className="plb-sheet">
          <img src={src} alt={alt} draggable={false} />
          <span className="plb-glint" aria-hidden="true" />
        </span>
        {caption && <figcaption className="plb-caption">{caption}</figcaption>}
      </figure>
      <p className="plb-hint" aria-hidden="true">{t('lb.hint')}</p>
    </dialog>
  )
}
