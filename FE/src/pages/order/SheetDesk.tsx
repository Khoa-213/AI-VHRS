import { MagnifyingGlassMinus, MagnifyingGlassPlus } from '@phosphor-icons/react'
import { useEffect, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from 'react'
import { useT } from '../../i18n'

const ZOOM = 2.6
const LENS = 180

/**
 * The order's sheet laid on the desk: tilted a little as if just put down, straightening and lifting under the pointer.
 * The loupe waits for its button (owner 2026-12-03): the sheet is shown as is, and only after the magnifier is pressed does
 * a loupe follow a mouse over the picture so the customer can read the strokes on a full sheet. Pressing it again or Esc
 * puts it away. The button shows only when the sheet is a picture and the device has a mouse.
 *
 * The sheet is a letter in its envelope (owner 2026-12-03, chosen over a robot's bed and a coloured stage): it rises out of
 * the open envelope when the page opens and lifts further under the pointer; the stage takes a hint of the paper's colour.
 * Once the order is on its way (`sealed`) the flap is closed with a stamp, and pointing at it opens the flap and draws the
 * letter out.
 */
export default function SheetDesk({ children, tone, sealed = false, stamp }: { children: ReactNode; tone?: string | null; sealed?: boolean; stamp?: string }) {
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
      className={`or-stage ov-desk${armed ? ' ov-desk--armed' : ''}${lens ? ' ov-desk--lens' : ''}${sealed ? ' ov-desk--sealed' : ''}`}
      onPointerMove={move}
      onPointerLeave={() => setLens(null)}
      style={tone ? ({ '--desk-tone': tone } as CSSProperties) : undefined}
    >
      <span className="ov-env" aria-hidden="true">
        <span className="ov-env-back" />
        <span className="ov-env-flap" />
      </span>
      <div className="ov-env-sheet">{children}</div>
      <span className="ov-env-front" aria-hidden="true">
        {sealed && <span className="ov-env-seal" />}
        {sealed && stamp && <span className="ov-env-stamp vh-mono">{stamp}</span>}
      </span>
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
