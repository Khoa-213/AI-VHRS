import { useRef, useState, type PointerEvent, type ReactNode } from 'react'

const ZOOM = 2.6
const LENS = 180

/**
 * The order's sheet laid on the desk: tilted a little as if just put down, straightening and lifting under the pointer,
 * with a loupe that follows a mouse over a picture so the customer can read the strokes on a full sheet. Touch and
 * keyboard users see the sheet as is.
 */
export default function SheetDesk({ children }: { children: ReactNode }) {
  const desk = useRef<HTMLDivElement>(null)
  const [lens, setLens] = useState<{ x: number; y: number; src: string; w: number; h: number; bx: number; by: number } | null>(null)

  const move = (e: PointerEvent<HTMLDivElement>) => {
    const img = e.pointerType === 'mouse' ? (e.target as HTMLElement).closest<HTMLImageElement>('img.opv-img') : null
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

  return (
    <div ref={desk} className={`or-stage ov-desk${lens ? ' ov-desk--lens' : ''}`} onPointerMove={move} onPointerLeave={() => setLens(null)}>
      {children}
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
