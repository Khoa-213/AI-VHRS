import { useEffect, useRef, useState, type CSSProperties, type Dispatch, type ReactNode, type SetStateAction } from 'react'
import { Minus, PencilSimpleLine, Plus, Ruler, X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import type { Alignment, SheetSize, Template } from '../../services/orders'
import PlaceSettings from './PlaceSettings'
import TemplateCard from './TemplateCard'
import type { Place } from './textPlace'
import './quick-style.css'
import './shelf.css'

/** The backend's limits for the letter height (`text_layout`), and the height its preview uses when none is chosen. */
const MIN_MM = 4
const MAX_MM = 100
const PREVIEW_MM = 9

/**
 * The text settings a customer most often wants to change once the paper is chosen, under the preview of the later
 * steps: letter height (− / +), the writing style (a dialog with the style cards) and the layout ("Adjust margins": a
 * dialog with step 1's placement dropdowns beside the live preview). They change the same form state as step 1, so the
 * preview is drawn again on the chosen paper and the draft saves as usual.
 */
export default function QuickTextStyle({ fontSize, onFontSize, templates, templateId, onTemplate, text, broken, onBroken, alignment, onAlignment, place, onPlace, sheet, preview, disabled = false }: {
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
  alignment: Alignment | null
  onAlignment: (a: Alignment | null) => void
  place: Place
  onPlace: Dispatch<SetStateAction<Place>>
  sheet: SheetSize
  /** The styled preview of the words (the same picture as the box above), shown beside the layout settings. */
  preview: string | null
  disabled?: boolean
}) {
  const t = useT()
  const [picking, setPicking] = useState(false)
  const [placing, setPlacing] = useState(false)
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
        <button type="button" className="co-quick-link" disabled={disabled || !templates.length} onClick={() => setPicking(true)}>
          <PencilSimpleLine size={13} aria-hidden="true" /> <span>{t('co.quick.change')}</span>
        </button>
      </div>
      <div className="co-quick-row">
        <span className="co-quick-label">{t('co.quick.layout')}</span>
        <span className="co-quick-name">
          {t('co.quick.layoutSum', { align: alignment ? t(`co.align.${alignment}`) : t('co.quick.auto'), pos: t(`co.place.${place.vertical}`) })}
        </span>
        <button type="button" className="co-quick-link" disabled={disabled} onClick={() => setPlacing(true)}>
          <Ruler size={13} aria-hidden="true" /> <span>{t('co.quick.layoutBtn')}</span>
        </button>
      </div>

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
      {placing && (
        <LayoutDialog onClose={() => setPlacing(false)} preview={preview}>
          <PlaceSettings alignment={alignment} onAlignment={onAlignment} place={place} onPlace={onPlace} sheet={sheet} />
        </LayoutDialog>
      )}
    </div>
  )
}

/** "Adjust margins": the placement dropdowns on the left, the page as the robot will write it on the right. */
function LayoutDialog({ preview, onClose, children }: { preview: string | null; onClose: () => void; children: ReactNode }) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const d = dialog.current
    if (d && !d.open) d.showModal()
  }, [])

  return (
    <dialog ref={dialog} className="co-quick-dialog co-quick-dialog--layout" aria-labelledby="co-quick-layout-title" onClose={onClose} onCancel={onClose}>
      <header className="co-quick-dialog-head">
        <div>
          <b id="co-quick-layout-title">{t('co.quick.layoutTitle')}</b>
          <p className="co-sub-hint">{t('co.quick.layoutHint')}</p>
        </div>
        <button type="button" className="co-quick-btn" aria-label={t('co.quick.close')} onClick={() => dialog.current?.close()}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <div className="co-quick-layout">
        <div className="co-quick-layout-form">{children}</div>
        <div className="co-quick-layout-live" aria-live="polite">
          {preview ? <img src={preview} alt={t('co.previewAlt')} /> : <span className="co-hint">{t('co.previewWait')}</span>}
        </div>
      </div>
      <footer className="co-quick-dialog-foot">
        <button type="button" className="co-btn co-btn--solid co-btn--sm" onClick={() => dialog.current?.close()}>{t('co.quick.done')}</button>
      </footer>
    </dialog>
  )
}

/** The writing styles as picture cards in a dialog: the "Change style" button here, and the assistant's answers. */
export function StylePicker({ templates, templateId, text, broken, onBroken, onPick, onClose }: {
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
      {/* One group per kind of style, as the backend names them (the shelf of step 1 groups them the same way). */}
      <div className="co-quick-tray">
        {[...new Set(templates.map((s) => s.kind))].map((kind) => (
          <section key={kind} className="co-quick-group" aria-label={t(`tpl.${kind}`)}>
            <h3 className="co-quick-group-title">{t(`tpl.${kind}`)}</h3>
            <div className="co-shelf-grid" style={{ '--tile': '176px' } as CSSProperties}>
              {templates.filter((s) => s.kind === kind).map((s) => (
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
          </section>
        ))}
      </div>
    </dialog>
  )
}
