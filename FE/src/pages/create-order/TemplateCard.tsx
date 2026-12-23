import { useState } from 'react'
import { Check } from '@phosphor-icons/react'
import { useT, useTn } from '../../i18n'
import { templateCardUrl, type Template } from '../../services/orders'
import TileName from './TileName'
import './template-tile.css'

/** What the card shows: the customer's words drawn now, the template's stored sample, or nothing. */
type Stage = 'live' | 'stored' | 'none'

/**
 * One writing style with a picture of the customer's own words (their first line), cut to the words. Every picture is
 * drawn by the backend from the strokes the robot follows; the browser never draws letters with a font of its own.
 * When the live picture fails (the server is waking up, a character the style lacks) the template's stored sample is
 * shown and the style can still be picked. Only when that fails too is the card disabled: a style the backend cannot
 * draw at all cannot be sketched either.
 */
export default function TemplateCard({
  template, text, on, broken, onPick, onBroken, tile = false,
}: {
  template: Template
  text: string
  on: boolean
  broken: boolean
  onPick: () => void
  onBroken: () => void
  /** On a shelf: a slip of paper with the words, lifted on hover and raised with a tick when chosen (`shelf.css`). */
  tile?: boolean
}) {
  const t = useT()
  const tn = useTn()
  const live = templateCardUrl(template.id, text)
  // What failed, and for which words: new words get a new try at the live picture.
  const [fallen, setFallen] = useState<{ url: string; stage: Stage } | null>(null)
  const stage: Stage = fallen?.url === live ? fallen.stage : 'live'

  const failed = () => {
    if (stage === 'live' && template.previewUrl) return setFallen({ url: live, stage: 'stored' })
    setFallen({ url: live, stage: 'none' })
    onBroken()
  }
  const src = stage === 'live' ? live : stage === 'stored' ? template.previewUrl : null

  const picture = broken || !src
    ? <span className="co-font-none">{t('co.templateNoPreview')}</span>
    : <img key={src} src={src} alt={t('co.templateAlt', { name: tn(template.name) })} loading="lazy" onError={failed} />

  if (tile) {
    return (
      <button type="button" className={`co-ftile${on ? ' on' : ''}${broken ? ' off' : ''}`} aria-pressed={on} disabled={broken} onClick={onPick}>
        <span className="co-ftile-slip">
          {picture}
          {on && <span className="co-ftile-check" aria-hidden="true"><Check size={12} weight="bold" /></span>}
        </span>
        <TileName name={template.name} className="co-ftile-name" />
      </button>
    )
  }

  return (
    <button className={`co-opt co-font${on ? ' on' : ''}${broken ? ' off' : ''}`} disabled={broken} onClick={onPick}>
      <span className="co-font-frame">{picture}</span>
      <span className="co-font-name">{tn(template.name)}</span>
      <span className="co-opt-sub">{t(`tpl.${template.kind}`)}</span>
    </button>
  )
}
