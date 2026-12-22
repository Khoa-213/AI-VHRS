import { useState, type CSSProperties } from 'react'
import { Check } from '@phosphor-icons/react'
import { useT, useTn } from '../../i18n'
import type { Paper } from '../../services/orders'
import { fmt } from '../../utils/format'
import { PaperThumb } from './PaperPhoto'
import Shelf from './Shelf'
import TileName from './TileName'
import './paper-shelf.css'

/**
 * The papers on a shelf (`Shelf.tsx`) instead of one long grid. The groups come from what the backend says about each
 * paper, not from its name: a printed sheet (it has a sheet picture or printed lines), a coloured one (it has a colour),
 * and the rest (plain and card). A line under the shelf names the chosen paper.
 */
type PaperGroup = 'letter' | 'color' | 'plain'
const GROUPS: PaperGroup[] = ['letter', 'color', 'plain']
const paperGroup = (p: Paper): PaperGroup => (p.faceUrl || p.ruled ? 'letter' : p.toneHex ? 'color' : 'plain')

export default function PaperShelf({ papers, paperId, onPick }: {
  papers: Paper[]
  paperId: number | null
  onPick: (id: number) => void
}) {
  const t = useT()
  const tn = useTn()
  const picked = papers.find((p) => p.id === paperId)
  const groups = GROUPS.map((g) => ({ key: g, label: t(`co.shelf.group.${g}`), items: papers.filter((p) => paperGroup(p) === g) }))

  return (
    <>
      <Shelf
        groups={groups}
        tile={104}
        peek={{ w: 62, h: 88, background: (p) => (p.faceUrl ? `url("${p.faceUrl}") center / cover, #fbfaf5` : p.toneHex ?? undefined) }}
        keyOf={(p) => p.id}
        isOn={(p) => p.id === paperId}
        render={(p) => <Sheet paper={p} on={p.id === paperId} onPick={onPick} />}
      />
      {picked && (
        <p className="co-shelf-picked" role="status">
          <span className="co-shelf-dot" style={{ background: picked.toneHex ?? '#fbfaf5' }} aria-hidden="true" />
          <span>
            <b>{tn(picked.name)}</b>
            {' · '}{t('co.paperSpec', { gsm: picked.gsm, surface: t(`surface.${picked.surface}`), size: picked.size })}
            {' · '}{t('co.perSheet', { price: fmt(picked.unitPrice) })}
            {picked.ruled && <>{' · '}{t('co.shelf.ruled')}</>}
          </span>
        </p>
      )}
    </>
  )
}

/** A small sheet: the paper's own picture, else its colour, else the catalog photo. */
function Sheet({ paper, on, onPick }: { paper: Paper; on: boolean; onPick: (id: number) => void }) {
  const t = useT()
  const [faceFailed, setFaceFailed] = useState(false)
  const face = paper.faceUrl && !faceFailed ? paper.faceUrl : null
  const style = paper.toneHex ? ({ '--sheet': paper.toneHex } as CSSProperties) : undefined
  return (
    <button
      type="button"
      className={`co-ptile${on ? ' on' : ''}`}
      aria-pressed={on}
      onClick={() => onPick(paper.id)}
    >
      <span className="co-ptile-paper" style={style}>
        {face ? (
          <img src={face} alt="" loading="lazy" onError={() => setFaceFailed(true)} />
        ) : !paper.toneHex ? (
          <PaperThumb photo={paper.imageUrl} />
        ) : null}
        <span className="co-ptile-size" aria-hidden="true">{paper.size}</span>
        {on && <span className="co-ptile-check" aria-hidden="true"><Check size={12} weight="bold" /></span>}
      </span>
      <TileName name={paper.name} detail={t('co.paperSpec', { gsm: paper.gsm, surface: t(`surface.${paper.surface}`), size: paper.size })} />
      <span className="co-ptile-price">{t('co.perSheet', { price: fmt(paper.unitPrice) })}</span>
    </button>
  )
}
