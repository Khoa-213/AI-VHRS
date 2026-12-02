import { useT } from '../../i18n'
import type { Ink } from '../../services/orders'
import { fmt } from '../../utils/format'
import { LineTile } from './PenShelf'
import Shelf from './Shelf'
import './paper-shelf.css'
import './pen-shelf.css'

/**
 * The inks of the chosen pen on the same shelf as the papers and pens: each ink is the pen's line drawn in that colour
 * on a paper swatch (at least a medium width, so a fine pen still shows its colour), with the same lift, ring and tick,
 * and a line under the shelf names the chosen ink.
 */
export default function InkShelf({ inks, inkId, penWidthMm, onPick }: {
  inks: Ink[]
  inkId: number | null
  /** The chosen pen's line width (mm): the swatches show the ink as that pen writes it. */
  penWidthMm: number | null
  onPick: (id: number) => void
}) {
  const t = useT()
  const picked = inks.find((i) => i.id === inkId)
  const width = Math.max(0.45, penWidthMm ?? 0.5)
  const price = (i: Ink) => (i.unitPrice > 0 ? '+' + fmt(i.unitPrice) : t('co.included'))

  return (
    <>
      <Shelf
        groups={[{ key: 'all', label: t('co.ink'), items: inks }]}
        tile={104}
        peek={{ w: 62, h: 46, background: (i) => i.hex ?? undefined }}
        keyOf={(i) => i.id}
        isOn={(i) => i.id === inkId}
        render={(i) => (
          <LineTile on={i.id === inkId} onClick={() => onPick(i.id)} title={i.name} widthMm={width} color={i.hex} name={i.name} price={price(i)} />
        )}
      />
      {picked && (
        <p className="co-shelf-picked" role="status">
          <span className="co-shelf-dot co-ink-dot--round" style={{ background: picked.hex ?? 'var(--t5)' }} aria-hidden="true" />
          <span>
            <b>{picked.name}</b>
            {' · '}{price(picked)}
          </span>
        </p>
      )}
    </>
  )
}
