import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { Minus, PencilSimpleLine, Plus, X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import type { Template } from '../../services/orders'
import TemplateCard from './TemplateCard'
import './quick-style.css'
import './shelf.css'

/** The backend's limits for the letter height (`text_layout`), and the height its preview uses when none is chosen. */
const MIN_MM = 4
const MAX_MM = 100
const PREVIEW_MM = 9

/**
 * The two text settings a customer most often wants to change once the paper is chosen, under the preview of the later
 * steps: letter height (− / +) and the writing style (a dialog with the style cards). They change the same form state as
 * step 1, so the preview is drawn again on the chosen paper and the draft saves as usual. Margins and alignment stay in
 * step 1 (`onMore`).
 */
export default function QuickTextStyle({ fontSize, onFontSize, templates, templateId, onTemplate, text, broken, onBroken, onMore, disabled = false }: {
  /** The form's letter height, as typed in step 1: '' = the workshop chooses. */
  fontSize: string
  onFontSize: (v: string) => void
  templates: Template[]
  templateId: number | null
  onTemplate: (id: number) => void
  /** The words drawn on the style cards. */
  text: string
  broken: number[]
  onBroken: (id: number) => void
  onMore: () => void
  disabled?: boolean
}) {
  const t = useT()
  const [picking, setPicking] = useState(false)
  const size = Number(fontSize)
  const set = size > 0 ? size : null
  const step = (d: number) => {
    const next = Math.min(MAX_MM, Math.max(MIN_MM, Math.round((set ?? PREVIEW_MM) + d)))
    onFontSize(String(next))
  }
  const current = templates.find((x) => x.id === templateId)

  return (
    <div className="co-quick" role="group" aria-labelledby="co-quick-title">
      <span id="co-quick-title" className="co-quick-title">{t('co.quick.title')}</span>
      <div className="co-quick-row">
        <span className="co-quick-label">{t('co.quick.size')}</span>
        <div className="co-quick-step">
          <button type="button" className="co-quick-btn" aria-label={t('co.quick.smaller')} disabled={disabled || (set ?? PREVIEW_MM) <= MIN_MM} onClick={() => step(-1)}>
            <Minus size={14} weight="bold" aria-hidden="true" />
          </button>
          <output className="co-quick-val vh-mono" aria-live="polite">{set ? t('co.quick.mm', { n: set }) : t('co.quick.auto')}</output>
          <button type="button" className="co-quick-btn" aria-label={t('co.quick.bigger')} disabled={disabled || (set ?? PREVIEW_MM) >= MAX_MM} onClick={() => step(1)}>
            <Plus size={14} weight="bold" aria-hidden="true" />
          </button>
        </div>
        {set !== null && (
          <button type="button" className="vh-link co-quick-reset" disabled={disabled} onClick={() => onFontSize('')}>{t('co.quick.reset')}</button>
        )}
      </div>
      <div className="co-quick-row">
        <span className="co-quick-label">{t('co.quick.style')}</span>
        <span className="co-quick-name">{current?.name ?? t('co.quick.noStyle')}</span>
        <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={disabled || !templates.length} onClick={() => setPicking(true)}>
          <PencilSimpleLine size={14} aria-hidden="true" /> {t('co.quick.change')}
        </button>
      </div>
      <button type="button" className="vh-link co-quick-more" onClick={onMore}>{t('co.quick.more')}</button>

      {picking && (
        <StylePicker
          templates={templates}
          templateId={templateId}
          text={text}
          broken={broken}
          onBroken={onBroken}
          onPick={(id) => {
            onTemplate(id)
            setPicking(false)
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  )
}

function StylePicker({ templates, templateId, text, broken, onBroken, onPick, onClose }: {
  templates: Template[]
  templateId: number | null
  text: string
  broken: number[]
  onBroken: (id: number) => void
  onPick: (id: number) => void
  onClose: () => void
}) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const d = dialog.current
    if (d && !d.open) d.showModal()
  }, [])

  return (
    <dialog ref={dialog} className="co-quick-dialog" aria-labelledby="co-quick-pick-title" onClose={onClose} onCancel={onClose}>
      <header className="co-quick-dialog-head">
        <div>
          <b id="co-quick-pick-title">{t('co.quick.pickTitle')}</b>
          <p className="co-sub-hint">{t('co.quick.pickHint')}</p>
        </div>
        <button type="button" className="co-quick-btn" aria-label={t('co.quick.close')} onClick={() => dialog.current?.close()}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <div className="co-shelf-grid co-quick-tray" style={{ '--tile': '176px' } as CSSProperties} role="group" aria-label={t('co.styleLabel')}>
        {templates.map((s) => (
          <TemplateCard
            tile
            key={s.id}
            template={s}
            text={text}
            on={templateId === s.id}
            onPick={() => onPick(s.id)}
            onBroken={() => onBroken(s.id)}
            broken={broken.includes(s.id)}
          />
        ))}
      </div>
    </dialog>
  )
}
