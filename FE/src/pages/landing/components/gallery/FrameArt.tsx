import type { CSSProperties } from 'react'

/*
 * The framed print of the picture-rail wall: moulding with its relief, an optional bevel-cut mat, the picture behind glass
 * and the brass picture light above it. Sizes are in "frame units" (`unit` px), so the same frame can be drawn small on the
 * wall and large elsewhere.
 */
export type FrameStyle = 'black' | 'oak' | 'white'

export interface Shape { frame: FrameStyle; mold: number; mat: number; matB: number; w: number; h: number }

const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))

export function shapeOf(aspect: number, frame: FrameStyle, withMat: boolean): Shape {
  const a = clamp(aspect, 0.4, 2.5)
  const mold = frame === 'oak' ? 0.068 : frame === 'white' ? 0.058 : 0.046
  const mat = withMat ? 0.11 : 0
  const matB = withMat ? 0.022 : 0
  const iw = Math.sqrt(a)
  return { frame, mold, mat, matB, w: iw + 2 * (mold + mat), h: 1 / iw + 2 * (mold + mat) + matB }
}

const FRAME_BASE: Record<FrameStyle, string> = {
  black: 'color-mix(in oklab, black 82%, white)',
  oak: 'color-mix(in oklab, burlywood 62%, peru)',
  white: 'color-mix(in oklab, white 96%, wheat)',
}
const FRAME_RELIEF: Record<FrameStyle, readonly number[]> = {
  black: [-0.45, 0.22, 0.06, -0.14, -0.5, 1],
  oak: [-0.36, 0.18, 0.05, -0.12, -0.42, 1],
  white: [-0.15, 0.05, 0.02, -0.05, -0.2, 0.55],
}
export const BRASS = 'linear-gradient(to bottom, color-mix(in oklab, gold 35%, white) 0%, color-mix(in oklab, goldenrod 80%, white) 32%, color-mix(in oklab, darkgoldenrod 85%, black) 72%, color-mix(in oklab, darkgoldenrod 55%, black) 100%)'
const BRASS_DIM = 'linear-gradient(to bottom, color-mix(in oklab, goldenrod 50%, white) 0%, color-mix(in oklab, darkgoldenrod 78%, black) 38%, color-mix(in oklab, darkgoldenrod 48%, black) 100%)'
export const BRASS_SIDE = 'linear-gradient(to right, color-mix(in oklab, goldenrod 70%, white), color-mix(in oklab, darkgoldenrod 80%, black) 70%, color-mix(in oklab, darkgoldenrod 50%, black))'
const WARM = 'color-mix(in oklab, white 55%, gold)'
const PAPER = 'color-mix(in oklab, white 95%, wheat)'

function mix(color: string, amount: number) {
  if (amount === 0) return color
  const keep = Math.round((1 - Math.min(1, Math.abs(amount))) * 1000) / 10
  return `color-mix(in oklab, ${color} ${keep}%, ${amount > 0 ? 'white' : 'black'})`
}

function tone(amount: number) {
  const c = `color-mix(in oklab, ${amount > 0 ? 'white' : 'black'} ${Math.round(Math.abs(amount) * 100)}%, transparent)`
  return `linear-gradient(${c}, ${c})`
}

const abs: CSSProperties = { position: 'absolute', display: 'block' }

function Moulding({ frame, m }: { frame: FrameStyle; m: number }) {
  const base = FRAME_BASE[frame]
  const [outer, crest, shoulder, cove, lip, light] = FRAME_RELIEF[frame]
  const sides: { key: string; style: CSSProperties; dir: string; along: string; light: number }[] = [
    { key: 't', style: { left: 0, right: 0, top: 0, height: m, clipPath: `polygon(0 0, 100% 0, calc(100% - ${m}px) 100%, ${m}px 100%)` }, dir: 'to bottom', along: '178.6deg', light: 0.16 },
    { key: 'l', style: { left: 0, top: 0, bottom: 0, width: m, clipPath: `polygon(0 0, 100% ${m}px, 100% calc(100% - ${m}px), 0 100%)` }, dir: 'to right', along: '91.2deg', light: 0.04 },
    { key: 'r', style: { right: 0, top: 0, bottom: 0, width: m, clipPath: `polygon(0 ${m}px, 100% 0, 100% 100%, 0 calc(100% - ${m}px))` }, dir: 'to left', along: '88.9deg', light: -0.14 },
    { key: 'b', style: { left: 0, right: 0, bottom: 0, height: m, clipPath: `polygon(${m}px 0, calc(100% - ${m}px) 0, 100% 100%, 0 100%)` }, dir: 'to top', along: '1.3deg', light: -0.24 },
  ]
  return (
    <>
      {sides.map((side) => {
        const layers = [tone(side.light * light)]
        if (frame === 'oak') layers.push(`repeating-linear-gradient(${side.along}, transparent 0 1.7px, color-mix(in oklab, sienna 26%, transparent) 1.7px 2.3px, transparent 2.3px 4.4px, color-mix(in oklab, saddlebrown 16%, transparent) 4.4px 4.9px, transparent 4.9px 7.6px)`)
        layers.push(`linear-gradient(${side.dir}, ${mix(base, outer)} 0%, ${mix(base, crest)} 16%, ${mix(base, shoulder)} 32%, ${base} 56%, ${mix(base, cove)} 82%, ${mix(base, lip)} 100%)`)
        return <span key={side.key} aria-hidden="true" style={{ ...abs, ...side.style, background: layers.join(', ') }} />
      })}
    </>
  )
}

/** The brass picture light above the frame. */
function Fixture({ width, hood, arm }: { width: number; hood: number; arm: number }) {
  return (
    <span aria-hidden="true" style={{ ...abs, pointerEvents: 'none', left: '50%', transform: 'translateX(-50%)', bottom: '100%', width, height: arm + hood }}>
      {[0.26, 0.74].map((p) => (
        <span key={p} style={{ ...abs, bottom: 0, left: `calc(${p * 100}% - 0.75px)`, width: 1.5, height: arm + hood * 0.5, background: 'linear-gradient(to right, color-mix(in oklab, goldenrod 60%, white), color-mix(in oklab, darkgoldenrod 70%, black))' }} />
      ))}
      <span style={{ ...abs, left: 0, right: 0, top: 0, borderRadius: 999, height: hood, background: BRASS_DIM, boxShadow: '0 1px 2px color-mix(in oklab, black 35%, transparent)' }} />
      <span style={{ ...abs, top: 0, borderRadius: 999, background: '#fff', opacity: 0.3, left: '8%', right: '8%', height: Math.max(1, hood * 0.22), marginTop: hood * 0.12 }} />
    </span>
  )
}

/** `lit`: a fixed brightness of the picture light (0 to 1); left out, the wall's CSS turns it on (`.gw-light`). */
/** `tone`: the sheet's colour, shown until the picture is in. */
export default function FrameArt({ image, tone: sheetTone, shape, unit, lit }: { image: string | null; tone?: string | null; shape: Shape; unit: number; lit?: number }) {
  const m = Math.max(2, shape.mold * unit)
  const mat = shape.mat * unit
  const matB = shape.matB * unit
  const fixture = clamp(shape.w * unit * 0.46, 30, 190)
  const hood = clamp(unit * 0.05, 4, 12)
  const arm = clamp(unit * 0.07, 5, 20)
  const above = arm + hood
  const bevel = clamp(unit * 0.012, 1, 3)
  return (
    <>
      <Fixture width={fixture} hood={hood} arm={arm} />
      <span style={{ ...abs, inset: 0, borderRadius: 1.5, boxShadow: '0 0 0 0.6px color-mix(in oklab, black 45%, transparent)' }}>
        <Moulding frame={shape.frame} m={m} />
        <span style={{ ...abs, overflow: 'hidden', inset: m, background: mat ? `linear-gradient(to bottom, ${PAPER}, color-mix(in oklab, white 89%, wheat))` : 'var(--gw-muted)' }}>
          <span
            style={{
              ...abs, overflow: 'hidden', background: sheetTone || 'var(--gw-muted)', left: mat, right: mat, top: mat, bottom: mat + matB,
              boxShadow: mat ? `0 0 0 ${bevel}px color-mix(in oklab, white 97%, wheat), 0 0 0 ${bevel + 0.6}px color-mix(in oklab, black 16%, transparent), ${bevel * 0.6}px ${bevel}px ${bevel * 1.6}px ${bevel}px color-mix(in oklab, black 9%, transparent)` : undefined,
            }}
          >
            {image ? <img src={image} alt="" draggable={false} decoding="async" className="gw-img" /> : <span className="gw-wait" aria-hidden="true" />}
          </span>
          <span aria-hidden="true" style={{ ...abs, pointerEvents: 'none', inset: 0, boxShadow: `inset 0 ${(m * 0.45).toFixed(1)}px ${(m * 0.9).toFixed(1)}px color-mix(in oklab, black 30%, transparent), inset ${(m * 0.2).toFixed(1)}px 0 ${(m * 0.5).toFixed(1)}px color-mix(in oklab, black 12%, transparent), inset 0 0 0 0.5px color-mix(in oklab, black 45%, transparent)` }} />
          <span aria-hidden="true" style={{ ...abs, pointerEvents: 'none', inset: 0, overflow: 'hidden' }}>
            <span style={{ ...abs, inset: 0, background: 'linear-gradient(to bottom, color-mix(in oklab, white 9%, transparent), transparent 30%)' }} />
            <span className="gw-glare" style={{ ...abs, top: 0, bottom: 0, left: '-50%', width: '200%', background: 'linear-gradient(112deg, transparent 37%, color-mix(in oklab, white 10%, transparent) 43.5%, color-mix(in oklab, white 4%, transparent) 50%, transparent 56%)' }} />
          </span>
        </span>
        <span className="gw-light" aria-hidden="true" style={{ ...abs, pointerEvents: 'none', mixBlendMode: 'screen', left: 0, right: 0, top: -above, bottom: 0, ...(lit === undefined ? null : { opacity: lit }) }}>
          <span style={{ ...abs, left: '50%', transform: 'translateX(-50%)', borderRadius: 999, top: 0, width: fixture, height: hood, background: BRASS, opacity: 0.55 }} />
          <span style={{ ...abs, left: '50%', transform: 'translateX(-50%)', borderRadius: 999, top: hood * 0.6, width: fixture * 0.86, height: Math.max(2, hood * 0.45), background: WARM, boxShadow: `0 0 ${(hood * 1.8).toFixed(1)}px ${(hood * 0.6).toFixed(1)}px color-mix(in oklab, gold 55%, transparent)` }} />
          <span style={{ ...abs, left: m * 0.4, right: m * 0.4, top: above - 1, height: m * 1.8, background: `radial-gradient(55% 100% at 50% 0%, color-mix(in oklab, ${WARM} 75%, transparent), transparent)` }} />
          <span style={{ ...abs, left: m, right: m, top: above + m * 0.2, bottom: m, background: `radial-gradient(95% 78% at 50% 0%, color-mix(in oklab, ${WARM} 50%, transparent) 0%, color-mix(in oklab, ${WARM} 18%, transparent) 46%, transparent 80%)` }} />
        </span>
        <span className="gw-dim" aria-hidden="true" style={{ ...abs, pointerEvents: 'none', inset: 0, background: '#000' }} />
      </span>
    </>
  )
}
