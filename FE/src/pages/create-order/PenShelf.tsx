import { Check } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import type { Pen } from '../../services/orders'
import { fmt } from '../../utils/format'
import Shelf from './Shelf'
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
            <b>{picked.name}</b>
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
    <button
      type="button"
      className={`co-pentile${on ? ' on' : ''}`}
      aria-pressed={on}
      title={`${t(`pen.${pen.category}`)} · ${t('co.penSpec', { mm: pen.strokeWidthMm })}`}
      onClick={() => onPick(pen.id)}
    >
      <span className="co-pentile-card">
        <svg viewBox="0 0 86 56" aria-hidden="true">
          <path d={SCRIBBLE} fill="none" stroke="currentColor" strokeWidth={lineOf(pen.strokeWidthMm)} strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span className="co-pentile-mm vh-mono" aria-hidden="true">{`${pen.strokeWidthMm} mm`}</span>
        {on && <span className="co-ptile-check" aria-hidden="true"><Check size={12} weight="bold" /></span>}
      </span>
      <span className="co-ptile-name">{pen.name}</span>
      <span className="co-ptile-price">{pen.surcharge ? '+' + fmt(pen.surcharge) : t('co.included')}</span>
    </button>
  )
}
