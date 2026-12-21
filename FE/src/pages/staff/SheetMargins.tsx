import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react'
import { useT } from '../../i18n'
import { n, nominal, type SheetDraft } from './sheetDraft'
import './sheet-margins.css'

/**
 * The margins of a paper set on its own sheet picture (owner 2026-12-21): the picture large, the writing area as a frame
 * whose four sides are dragged (or moved with the arrow keys) to where the printed lines start and end, the printed lines
 * of the draft drawn over it. Nothing is saved here: "Use this frame" puts the four margins into the paper's draft, which
 * the editor's Save sends (as the Manager's own values, which a later sheet picture never replaces).
 */
type Side = 'top' | 'bottom' | 'left' | 'right'
const SIDES: Side[] = ['top', 'bottom', 'left', 'right']
const KEY: Record<Side, 'mTop' | 'mBottom' | 'mLeft' | 'mRight'> = { top: 'mTop', bottom: 'mBottom', left: 'mLeft', right: 'mRight' }
const MIN_AREA = 10                  // mm left to write in, as the backend asks (MARGINS_TOO_LARGE)
const round = (v: number) => Math.round(v * 10) / 10

export default function SheetMargins({ d, picture, onApply, onClose }: {
  d: SheetDraft
  picture: string
  onApply: (m: Pick<SheetDraft, 'mTop' | 'mBottom' | 'mLeft' | 'mRight'>) => void
  onClose: () => void
}) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)
  const svg = useRef<SVGSVGElement>(null)
  const [nw, nh] = nominal(d.size, d.orientation)
  const W = n(d.w) || nw, H = n(d.h) || nh
  const [m, setM] = useState<Record<Side, number>>(() => ({
    top: n(d.mTop) ?? 0, bottom: n(d.mBottom) ?? 0, left: n(d.mLeft) ?? 0, right: n(d.mRight) ?? 0,
  }))
  const [drag, setDrag] = useState<Side | null>(null)

  useEffect(() => {
    const el = dialog.current
    if (el && !el.open) el.showModal()
  }, [])

  /** A side moved to `mm` from its own edge, kept on the sheet and leaving MIN_AREA to write in. */
  const put = (side: Side, mm: number) => setM((old) => {
    const across = side === 'left' || side === 'right' ? W : H
    const other = old[side === 'left' ? 'right' : side === 'right' ? 'left' : side === 'top' ? 'bottom' : 'top']
    return { ...old, [side]: round(Math.min(Math.max(0, mm), across - other - MIN_AREA)) }
  })

  /** The pointer's place on the sheet, in mm. */
  const at = (e: PointerEvent) => {
    const el = svg.current!
    const m = el.getScreenCTM()
    if (!m) return [0, 0] as const
    const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse())
    return [pt.x, pt.y] as const
  }
  const move = (e: PointerEvent) => {
    if (!drag) return
    const [x, y] = at(e)
    put(drag, drag === 'left' ? x : drag === 'right' ? W - x : drag === 'top' ? y : H - y)
  }
  const grab = (side: Side) => (e: PointerEvent) => {
    e.preventDefault()
    ;(e.target as Element).setPointerCapture(e.pointerId)
    setDrag(side)
  }
  const key = (side: Side) => (e: KeyboardEvent) => {
    const step = e.shiftKey ? 5 : 0.5
    // the arrow that points away from the side's own edge makes the margin larger
    const grow = { left: 'ArrowRight', right: 'ArrowLeft', top: 'ArrowDown', bottom: 'ArrowUp' }[side]
    const shrink = { left: 'ArrowLeft', right: 'ArrowRight', top: 'ArrowUp', bottom: 'ArrowDown' }[side]
    if (e.key !== grow && e.key !== shrink) return
    e.preventDefault()
    put(side, m[side] + (e.key === grow ? step : -step))
  }

  const area = { x: m.left, y: m.top, w: W - m.left - m.right, h: H - m.top - m.bottom }
  const f = n(d.firstLine), p = n(d.pitch)
  const lines: number[] = []           // the printed lines the text can stand on: inside the frame, as the backend uses them
  if (d.ruled && f !== null && p !== null && 3 <= p) for (let y = f; y <= H - m.bottom && lines.length < 80; y += p) if (y >= m.top) lines.push(y)
  const grip = Math.min(W, H) * 0.035                       // half the length of the drawn handle, in mm
  const handle = (side: Side) => {
    const v = side === 'left' || side === 'right'
    const x = side === 'left' ? area.x : side === 'right' ? area.x + area.w : area.x + area.w / 2
    const y = side === 'top' ? area.y : side === 'bottom' ? area.y + area.h : area.y + area.h / 2
    return (
      <g key={side} className={`smx-side smx-${v ? 'v' : 'h'}${drag === side ? ' on' : ''}`}
        role="slider" tabIndex={0} aria-label={t(`mg.sh.${KEY[side]}`)} aria-valuenow={m[side]} aria-valuemin={0}
        aria-valuetext={`${m[side]} mm`} onPointerDown={grab(side)} onKeyDown={key(side)}>
        {v
          ? <line x1={x} x2={x} y1={area.y} y2={area.y + area.h} className="smx-hit" />
          : <line x1={area.x} x2={area.x + area.w} y1={y} y2={y} className="smx-hit" />}
        {v
          ? <line x1={x} x2={x} y1={y - grip} y2={y + grip} className="smx-grip" />
          : <line x1={x - grip} x2={x + grip} y1={y} y2={y} className="smx-grip" />}
      </g>
    )
  }

  return (
    <dialog ref={dialog} className="smx" aria-labelledby="smx-title" onClose={onClose}>
      <div className="smx-panel">
        <header>
          <h3 id="smx-title">{t('mg.sh.adjustTitle')}</h3>
          <p className="sd-sub">{t('mg.sh.adjustHint')}</p>
        </header>
        <div className="smx-body">
          <svg ref={svg} viewBox={`0 0 ${W} ${H}`} className="smx-sheet" style={{ '--r': W / H } as CSSProperties}
            onPointerMove={move} onPointerUp={() => setDrag(null)} onPointerCancel={() => setDrag(null)}
            aria-label={t('mg.sh.drawing', { w: W, h: H })}>
            <image href={picture} x={0} y={0} width={W} height={H} preserveAspectRatio="none" />
            {/* the margins dimmed, the writing area clear */}
            <path className="smx-dim" fillRule="evenodd"
              d={`M0 0H${W}V${H}H0Z M${area.x} ${area.y}h${area.w}v${area.h}h${-area.w}Z`} />
            {lines.map((y) => <line key={y} x1={area.x} x2={area.x + area.w} y1={y} y2={y} className="smx-line" />)}
            <rect x={area.x} y={area.y} width={area.w} height={area.h} className="smx-area" />
            {SIDES.map(handle)}
          </svg>
          <dl className="smx-values">
            {SIDES.map((s) => (
              <div key={s}><dt>{t(`mg.sh.${KEY[s]}`)}</dt><dd className="vh-mono">{m[s]} mm</dd></div>
            ))}
          </dl>
        </div>
        <footer>
          <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm" onClick={() => dialog.current?.close()}>{t('mg.m.cancel')}</button>
          <button type="button" className="vh-btn vh-btn--primary vh-btn--sm" onClick={() => {
            onApply({ mTop: String(m.top), mBottom: String(m.bottom), mLeft: String(m.left), mRight: String(m.right) })
            dialog.current?.close()
          }}>{t('mg.sh.adjustApply')}</button>
        </footer>
      </div>
    </dialog>
  )
}

/** The sheet picture with the writing area and printed lines the paper has now, read only (the paper's page): what the
    system read from the picture is seen at a glance, and a frame off the lines shows that the margins need the editor. */
export function SheetFace({ picture, w, h, margins, firstLine, pitch, label }: {
  picture: string
  w: number
  h: number
  margins: [number | null, number | null, number | null, number | null]
  firstLine: number | null
  pitch: number | null
  label: string
}) {
  const [top, bottom, left, right] = margins.map((x) => x ?? 0)
  const area = { x: left, y: top, w: w - left - right, h: h - top - bottom }
  const lines: number[] = []
  if (firstLine !== null && pitch !== null && 3 <= pitch) for (let y = firstLine; y <= h - bottom && lines.length < 80; y += pitch) if (y >= top) lines.push(y)
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="smx-face" style={{ '--r': w / h } as CSSProperties} role="img" aria-label={label}>
      <image href={picture} x={0} y={0} width={w} height={h} preserveAspectRatio="none" />
      {area.w > 0 && area.h > 0 && (
        <path className="smx-dim" fillRule="evenodd" d={`M0 0H${w}V${h}H0Z M${area.x} ${area.y}h${area.w}v${area.h}h${-area.w}Z`} />
      )}
      {lines.map((y) => <line key={y} x1={area.x} x2={area.x + area.w} y1={y} y2={y} className="smx-line" />)}
      {area.w > 0 && area.h > 0 && <rect x={area.x} y={area.y} width={area.w} height={area.h} className="smx-area" />}
    </svg>
  )
}
