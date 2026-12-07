import type { ReactNode } from 'react'
import { useT } from '../../i18n'
import { PICTURE_TYPES, type PictureDraft } from './paperPictures'

/** A frame that takes a picture by click or by drop, with Change and Remove under it. `children` is what the frame shows. */
export default function PictureDrop({ draft, label, className, children }: {
  draft: PictureDraft; label: string; className: string; children: ReactNode
}) {
  const t = useT()
  const input = (
    <input
      type="file" className="pd-input" accept={PICTURE_TYPES.join(',')} aria-label={label}
      onChange={(e) => { const f = e.target.files?.[0]; if (f) draft.pick(f); e.target.value = '' }}
    />
  )
  return (
    <div className="pd">
      <label
        className={`pd-frame ${className}${draft.shown ? ' has' : ''}`}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) draft.pick(f) }}
      >
        {children}
        {input}
      </label>
      {(draft.shown || draft.remove) && (
        <div className="pd-acts">
          {draft.shown && <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm mt-btn-quiet-danger" onClick={draft.clear}>{t('mg.pic.remove')}</button>}
          {draft.remove && <span className="sd-sub">{t('mg.pic.willRemove')}</span>}
        </div>
      )}
      {draft.error && <p className="wk-warn" role="alert">{t(draft.error)}</p>}
    </div>
  )
}
