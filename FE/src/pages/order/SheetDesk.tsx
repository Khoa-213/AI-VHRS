import { MagnifyingGlassMinus, MagnifyingGlassPlus } from '@phosphor-icons/react'
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import stampArt from '../../assets/logo-light.png'
import { useT } from '../../i18n'

const ZOOM = 2.6
const LENS = 180
/** The edge of a drop of sealing wax: a circle that ran a little. */
const WAX = 'M91.9 41.8 Q94.0 50.0 93.5 58.9 Q93.0 67.8 86.7 74.1 Q80.4 80.4 74.2 86.9 Q68.0 93.4 59.0 94.2 Q50.0 95.0 41.9 92.1 Q33.7 89.3 25.6 85.9 Q17.5 82.5 13.2 74.8 Q8.9 67.0 5.7 58.5 Q2.5 50.0 6.2 41.7 Q9.8 33.4 13.8 25.6 Q17.8 17.8 25.9 14.5 Q33.9 11.2 42.0 7.3 Q50.0 3.5 58.4 6.4 Q66.8 9.3 75.0 13.1 Q83.2 16.8 86.5 25.2 Q89.7 33.5 91.9 41.8Z'

/**
 * The order's sheet laid on the desk: tilted a little as if just put down, straightening and lifting under the pointer.
 * The loupe waits for its button (owner 2026-12-03): the sheet is shown as is, and only after the magnifier is pressed does
 * a loupe follow a mouse over the picture so the customer can read the strokes on a full sheet. Pressing it again or Esc
 * puts it away. The button shows only when the sheet is a picture and the device has a mouse.
 *
 * The desk is old post (owner 2026-12-03, after an envelope): crumpled kraft paper, an old postage stamp printed with the
 * workshop's mark and the order's price as its value, cancelled by a postmark with the day the order was sent, and the
 * letter itself closed with a drop of red sealing wax. The pieces arrive one after another when the page opens.
 */
interface Props {
  children: ReactNode
  /** The postmark: the day the order was sent, already formatted. */
  postmark?: string | null
  /** The value printed on the stamp: the order's price, already formatted. */
  value?: string | null
}

export default function SheetDesk({ children, postmark, value }: Props) {
  const t = useT()
  const desk = useRef<HTMLDivElement>(null)
  const [armed, setArmed] = useState(false)
  const [hasPicture, setHasPicture] = useState(false)
  const [lens, setLens] = useState<{ x: number; y: number; src: string; w: number; h: number; bx: number; by: number } | null>(null)

  // The preview turns into a picture once it has loaded (a sketch or the styled preview); the button follows it.
  useEffect(() => {
    const el = desk.current
    if (!el) return
    const check = () => setHasPicture(!!el.querySelector('img.opv-img'))
    check()
    const mo = new MutationObserver(check)
    mo.observe(el, { childList: true, subtree: true })
    return () => mo.disconnect()
  }, [])
  useEffect(() => {
    if (!hasPicture) { setArmed(false); setLens(null) }
  }, [hasPicture])
  useEffect(() => {
    if (!armed) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { setArmed(false); setLens(null) } }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [armed])

  const move = (e: PointerEvent<HTMLDivElement>) => {
    const img = armed && e.pointerType === 'mouse' ? (e.target as HTMLElement).closest<HTMLImageElement>('img.opv-img') : null
    const box = desk.current?.getBoundingClientRect()
    if (!img || !box || !img.currentSrc) {
      if (lens) setLens(null)
      return
    }
    const r = img.getBoundingClientRect()
    const w = r.width * ZOOM
    const h = r.height * ZOOM
    setLens({
      x: e.clientX - box.left,
      y: e.clientY - box.top,
      src: img.currentSrc,
      w,
      h,
      bx: LENS / 2 - ((e.clientX - r.left) / r.width) * w,
      by: LENS / 2 - ((e.clientY - r.top) / r.height) * h,
    })
  }

  const toggle = () => {
    setArmed((a) => !a)
    setLens(null)
  }

  return (
    <div
      ref={desk}
      className={`or-stage ov-desk${armed ? ' ov-desk--armed' : ''}${lens ? ' ov-desk--lens' : ''}`}
      onPointerMove={move}
      onPointerLeave={() => setLens(null)}
    >
      <span className="ov-stamp" aria-hidden="true">
        <span className="ov-stamp-face">
          <img src={stampArt} alt="" />
          {value && <b className="vh-mono">{value}</b>}
        </span>
      </span>
      {postmark && (
        <svg className="ov-postmark" viewBox="0 0 120 120" aria-hidden="true">
          <defs><path id="ov-pm-ring" d="M60 60 m-43 0 a43 43 0 1 1 86 0 a43 43 0 1 1 -86 0" /></defs>
          <circle cx="60" cy="60" r="56" />
          <circle cx="60" cy="60" r="33" />
          <text className="ov-postmark-ring"><textPath href="#ov-pm-ring">AI-VHRS · {t('ov.postmark')} · AI-VHRS · {t('ov.postmark')} ·</textPath></text>
          <text className="ov-postmark-day" x="60" y="63.5" textAnchor="middle">{postmark}</text>
        </svg>
      )}
      {postmark && (
        <svg className="ov-postmark-waves" viewBox="0 0 160 40" aria-hidden="true">
          {[6, 16, 26, 36].map((y) => <path key={y} d={`M0 ${y} q10 -6 20 0 t20 0 t20 0 t20 0 t20 0 t20 0 t20 0 t20 0`} />)}
        </svg>
      )}
      <div className="ov-sheet">
        {children}
        {hasPicture && (
          <svg className="ov-wax" viewBox="0 0 100 100" aria-hidden="true">
            <path className="ov-wax-drop" d={WAX} />
            <circle className="ov-wax-ring" cx="50" cy="50" r="30" />
            <text x="50" y="58" textAnchor="middle">AI</text>
          </svg>
        )}
      </div>
      {hasPicture && (
        <button type="button" className="ov-loupe-btn" aria-pressed={armed} onClick={toggle} title={t(armed ? 'ov.loupe.offHint' : 'ov.loupe.onHint')}>
          {armed ? <MagnifyingGlassMinus size={18} weight="bold" aria-hidden /> : <MagnifyingGlassPlus size={18} weight="bold" aria-hidden />}
          {t(armed ? 'ov.loupe.off' : 'ov.loupe.on')}
        </button>
      )}
      <span
        className={`ov-loupe${lens ? ' on' : ''}`}
        aria-hidden="true"
        style={lens ? {
          left: lens.x,
          top: lens.y,
          backgroundImage: `url("${lens.src}")`,
          backgroundSize: `${lens.w}px ${lens.h}px`,
          backgroundPosition: `${lens.bx}px ${lens.by}px`,
        } : undefined}
      />
    </div>
  )
}
