import type { ReactNode } from 'react'
import { Check } from '@phosphor-icons/react'
import { useT, useTn } from '../../i18n'
import type { Pen } from '../../services/orders'
import { fmt } from '../../utils/format'
import Shelf from './Shelf'
import TileName from './TileName'
import './paper-shelf.css'
import './pen-shelf.css'

/** A scribble on the swatch, drawn as thick as the pen writes (clamped so a fine pen still shows and a marker still fits). */
const SCRIBBLE = 'M20 30 C 27 11, 35 9, 41 22 S 55 37, 62 20 S 72 7, 78 14'
const lineOf = (mm: number) => Math.max(1, Math.min(7, mm * 6))

/**
 * The pens on the same shelf as the papers (`Shelf.tsx`), a few in one row, a long list one row per kind of pen (`category`):
 * each pen is a small swatch of paper with the line it draws, lifted on hover, raised with a tick when chosen, and a line
 * under the shelf names the chosen pen. The look follows `PaperShelf.tsx`.
 */
export default function PenShelf({ pens, penId, onPick }: {
  pens: Pen[]
  penId: number | null
  onPick: (id: number) => void
}) {
  const t = useT()
  const tn = useTn()
  const picked = pens.find((p) => p.id === penId)
  // A few pens sit in one row; a long list is split by kind of pen, as the backend names it.
  const kinds = [...new Set(pens.map((p) => p.category))]
  const groups = pens.length > 8 && kinds.length > 1
    ? kinds.map((k) => ({ key: k, label: t(`pen.${k}`), items: pens.filter((p) => p.category === k) }))
    : [{ key: 'all', label: t('co.pen'), items: pens }]

  return (
    <>
      <Shelf
        groups={groups}
        tile={104}
        peek={{ w: 62, h: 46 }}
        keyOf={(p) => p.id}
        isOn={(p) => p.id === penId}
        render={(p) => <PenTile pen={p} on={p.id === penId} onPick={onPick} />}
      />
      {picked && (
        <p className="co-shelf-picked" role="status">
          <span className="co-shelf-dot co-pen-dot" aria-hidden="true" />
          <span>
            <b>{tn(picked.name)}</b>
            {' · '}{t(`pen.${picked.category}`)}
            {' · '}{t('co.penSpec', { mm: picked.strokeWidthMm })}
            {' · '}{picked.surcharge ? '+' + fmt(picked.surcharge) : t('co.included')}
          </span>
        </p>
      )}
    </>
  )
}

function PenTile({ pen, on, onPick }: { pen: Pen; on: boolean; onPick: (id: number) => void }) {
  const t = useT()
  return (
    <LineTile
      on={on}
      onClick={() => onPick(pen.id)}
      title={`${t(`pen.${pen.category}`)} · ${t('co.penSpec', { mm: pen.strokeWidthMm })}`}
      widthMm={pen.strokeWidthMm}
      badge={`${pen.strokeWidthMm} mm`}
      name={pen.name}
      price={pen.surcharge ? '+' + fmt(pen.surcharge) : t('co.included')}
    />
  )
}

/**
 * One pen on the shelf: a small paper swatch with a line drawn `widthMm` thick in dark ink,
 * lifted on hover, raised with a ring and a tick when chosen.
 */
function LineTile({ on, onClick, title, widthMm, badge, name, price }: {
  on: boolean
  onClick: () => void
  title?: string
  widthMm: number
  badge?: string
  name: string
  price: string
}) {
  return (
    <button type="button" className={`co-pentile${on ? ' on' : ''}`} aria-pressed={on} onClick={onClick}>
      <PenCard widthMm={widthMm} badge={badge}>
        {on && <span className="co-ptile-check" aria-hidden="true"><Check size={12} weight="bold" /></span>}
      </PenCard>
      <TileName name={name} detail={title} />
      <span className="co-ptile-price">{price}</span>
    </button>
  )
}

/**
 * The pen's swatch: paper-white with the line the pen draws, as thick as it writes. The line is written again when a
 * `.co-pentile` (the shelf) or a `.vh-row--peek` (the order page's details) is hovered. Also used on the order page.
 */
export function PenCard({ widthMm, badge, children }: { widthMm: number; badge?: string; children?: ReactNode }) {
  return (
    <span className="co-pentile-card">
      <svg viewBox="0 0 86 56" aria-hidden="true">
        <path d={SCRIBBLE} fill="none" stroke="currentColor" strokeWidth={lineOf(widthMm)} strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {badge && <span className="co-pentile-mm vh-mono" aria-hidden="true">{badge}</span>}
      {children}
    </span>
  )
}
