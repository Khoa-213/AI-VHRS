import type { CSSProperties, ReactNode } from 'react'
import { Check } from '@phosphor-icons/react'
import { useT, useTn } from '../../i18n'
import type { Ink } from '../../services/orders'
import { fmt } from '../../utils/format'
import Shelf from './Shelf'
import TileName from './TileName'
import './paper-shelf.css'
import './ink-shelf.css'

/**
 * The inks of the chosen pen on the same shelf as the papers and pens, but drawn as ink, not as a line (the pen tiles draw
 * the line, so an ink drawn the same way would read as another pen): a glossy drop of the colour above a small pool of it
 * on a paper swatch. On hover the drop falls and the pool ripples out; a chosen ink is raised with the ring and the tick,
 * and a line under the shelf names it.
 */
export default function InkShelf({ inks, inkId, onPick }: {
  inks: Ink[]
  inkId: number | null
  onPick: (id: number) => void
}) {
  const t = useT()
  const tn = useTn()
  const picked = inks.find((i) => i.id === inkId)
  const price = (i: Ink) => (i.unitPrice > 0 ? '+' + fmt(i.unitPrice) : t('co.included'))

  return (
    <>
      <Shelf
        groups={[{ key: 'all', label: t('co.ink'), items: inks }]}
        tile={104}
        peek={{ w: 62, h: 46, background: (i) => i.hex ?? undefined }}
        keyOf={(i) => i.id}
        isOn={(i) => i.id === inkId}
        render={(i) => <InkTile ink={i} on={i.id === inkId} price={price(i)} onPick={onPick} />}
      />
      {picked && (
        <p className="co-shelf-picked" role="status">
          <span className="co-shelf-dot co-inktile-dot" style={{ background: picked.hex ?? 'var(--t5)' }} aria-hidden="true" />
          <span>
            <b>{tn(picked.name)}</b>
            {' · '}{price(picked)}
          </span>
        </p>
      )}
    </>
  )
}

function InkTile({ ink, on, price, onPick }: { ink: Ink; on: boolean; price: string; onPick: (id: number) => void }) {
  return (
    <button type="button" className={`co-inktile${on ? ' on' : ''}`} aria-pressed={on} onClick={() => onPick(ink.id)}>
      <InkCard hex={ink.hex}>
        {on && <span className="co-ptile-check" aria-hidden="true"><Check size={12} weight="bold" /></span>}
      </InkCard>
      <TileName name={ink.name} />
      <span className="co-ptile-price">{price}</span>
    </button>
  )
}

/**
 * The ink's swatch: a glossy drop of the colour over a small pool of it on paper-white. The drop falls and the pool ripples
 * when a `.co-inktile` (the shelf) or a `.vh-row--peek` (the order page's details) is hovered. Also used on the order page.
 */
export function InkCard({ hex, children }: { hex: string | null | undefined; children?: ReactNode }) {
  const style = { '--ink': hex ?? '#6b7280' } as CSSProperties
  return (
    <span className="co-inktile-card" style={style}>
      <span className="co-inktile-pool" aria-hidden="true" />
      <span className="co-inktile-ripple" aria-hidden="true" />
      <svg className="co-inktile-drop" viewBox="0 0 24 32" aria-hidden="true">
        <path d="M12 1 C 12 1, 2 14, 2 21 a 10 10 0 0 0 20 0 C 22 14, 12 1, 12 1 Z" fill="var(--ink)" />
        <ellipse cx="8" cy="19" rx="2.2" ry="4" fill="#fff" opacity=".45" />
      </svg>
      {children}
    </span>
  )
}
