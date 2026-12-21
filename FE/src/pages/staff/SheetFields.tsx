import { useState } from 'react'
import { useT } from '../../i18n'
import { PAPER_SIZES, PAPER_SIZE_MM, SHEET_MIN_MM, SHEET_SLACK_MM } from '../../services/manage'
import { decOnly } from './catalogKit'
import { n, nominal, sheetProblem, withMeasure, type SheetDraft } from './sheetDraft'
import PictureDrop from './PictureDrop'
import SheetMargins from './SheetMargins'
import { faceOffShape, type PictureDraft } from './paperPictures'
import './sheet-fields.css'

/** The measured size first (owner 2026-12-06: any sheet, the class and orientation follow it), then the class and the way
    the sheet lies (still changeable), then the printed margins and ruling (`sheetDraft.ts`). */
export default function SheetFields({ value: d, onChange, measureRequired, face }: {
  value: SheetDraft
  onChange: (d: SheetDraft) => void
  /** A new paper must be measured; an existing one may go back to the nominal size (fields left empty). */
  measureRequired: boolean
  /** The sheet picture: the drawing of the sheet is where it is dropped. */
  face: PictureDraft
}) {
  const t = useT()
  const set = (patch: Partial<SheetDraft>) => onChange({ ...d, ...patch })
  const num = (k: keyof SheetDraft) => (e: { target: { value: string } }) => set({ [k]: decOnly(e.target.value) } as Partial<SheetDraft>)
  const measure = (k: 'w' | 'h') => (e: { target: { value: string } }) => onChange(withMeasure(d, { [k]: decOnly(e.target.value) }))
  const [nw, nh] = nominal(d.size, d.orientation)
  const problem = sheetProblem(d, measureRequired)
  const measured = n(d.w) !== null && n(d.h) !== null
  const offShape = faceOffShape(face, n(d.w) || nw, n(d.h) || nh)
  const [adjusting, setAdjusting] = useState(false)

  return (
    <div className="sh">
      <div className="sh-main">
        <div className="sh-fields">
          <div className="wk-form">
            <label className="vh-label">{t('mg.sh.w')}<input className="vh-input" inputMode="decimal" placeholder={String(nw)} value={d.w} onChange={measure('w')} /></label>
            <span className="sh-x" aria-hidden>×</span>
            <label className="vh-label">{t('mg.sh.h')}<input className="vh-input" inputMode="decimal" placeholder={String(nh)} value={d.h} onChange={measure('h')} /></label>
          </div>
          <p className="sd-sub">{t(measureRequired ? 'mg.sh.hintNew' : 'mg.sh.hintEdit', { w: nw, h: nh, slack: SHEET_SLACK_MM })}</p>
          <div className="wk-form">
            <label className="vh-label">{t('mg.size')}
              <select className="vh-select" value={d.size} onChange={(e) => set({ size: e.target.value })}>
                {PAPER_SIZES.map((x) => <option key={x} value={x}>{t('mg.sh.sizeOpt', { size: x, w: PAPER_SIZE_MM[x][0], h: PAPER_SIZE_MM[x][1] })}</option>)}
              </select>
            </label>
            <div className="vh-label">
              <span id="sh-orient">{t('mg.sh.orient')}</span>
              <span className="wk-tabs sh-orient" role="radiogroup" aria-labelledby="sh-orient">
                {(['PORTRAIT', 'LANDSCAPE'] as const).map((o) => (
                  <button key={o} type="button" role="radio" aria-checked={d.orientation === o} className={d.orientation === o ? 'on' : ''} onClick={() => set({ orientation: o })}>
                    {t(`mg.sh.${o}`)}
                  </button>
                ))}
              </span>
            </div>
          </div>
          {measured && !problem && <p className="sd-sub">{t('mg.sh.classAuto', { size: d.size, w: nw, h: nh })}</p>}
        </div>
        <div className="sh-face">
          <PictureDrop draft={face} label={t('mg.pic.face')} className="sh-drop">
            <SheetDrawing d={d} picture={face.shown} />
            <b>{t(face.shown ? 'mg.pic.change' : 'mg.pic.face')}</b>
          </PictureDrop>
          {face.shown && !offShape && (
            <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm sh-adjust" onClick={() => setAdjusting(true)}>{t('mg.sh.adjust')}</button>
          )}
          <p className="sd-sub">{t('mg.pic.faceHint')}</p>
        </div>
      </div>
      {offShape && <p className="wk-warn" role="alert">{t('mg.pic.shape', { size: d.size, w: n(d.w) || nw, h: n(d.h) || nh })}</p>}

      <details className="wk-lines" open={!!(d.mTop || d.mBottom || d.mLeft || d.mRight || d.ruled)}>
        <summary>{t('mg.sh.writing')}</summary>
        <p className="sd-sub">{t('mg.sh.writingHint')}</p>
        <div className="wk-form">
          <label className="vh-label">{t('mg.sh.mTop')}<input className="vh-input" inputMode="decimal" value={d.mTop} onChange={num('mTop')} /></label>
          <label className="vh-label">{t('mg.sh.mBottom')}<input className="vh-input" inputMode="decimal" value={d.mBottom} onChange={num('mBottom')} /></label>
          <label className="vh-label">{t('mg.sh.mLeft')}<input className="vh-input" inputMode="decimal" value={d.mLeft} onChange={num('mLeft')} /></label>
          <label className="vh-label">{t('mg.sh.mRight')}<input className="vh-input" inputMode="decimal" value={d.mRight} onChange={num('mRight')} /></label>
        </div>
        <label className="wk-check"><input type="checkbox" checked={d.ruled} onChange={(e) => set({ ruled: e.target.checked })} /> {t('mg.sh.ruled')}</label>
        {d.ruled && (
          <div className="wk-form">
            <label className="vh-label">{t('mg.sh.firstLine')}<input className="vh-input" inputMode="decimal" value={d.firstLine} onChange={num('firstLine')} /></label>
            <label className="vh-label">{t('mg.sh.pitch')}<input className="vh-input" inputMode="decimal" value={d.pitch} onChange={num('pitch')} /></label>
          </div>
        )}
      </details>

      {problem && <p className="wk-warn" role="status">{t(problem, { size: d.size, min: SHEET_MIN_MM })}</p>}
      {adjusting && face.shown && (
        <SheetMargins d={d} picture={face.shown} onApply={(m) => onChange({ ...d, ...m })} onClose={() => setAdjusting(false)} />
      )}
    </div>
  )
}

/** The sheet to scale, with the writing area inside the margins and the printed lines. Only a picture: no strokes. */
function SheetDrawing({ d, picture }: { d: SheetDraft; picture: string }) {
  const t = useT()
  const [nw, nh] = nominal(d.size, d.orientation)
  const W = n(d.w) || nw, H = n(d.h) || nh
  const [mt, mb, ml, mr] = [d.mTop, d.mBottom, d.mLeft, d.mRight].map((x) => Math.max(0, n(x) ?? 0))
  const f = n(d.firstLine), p = n(d.pitch)
  const lines: number[] = []
  if (d.ruled && f !== null && p !== null && 3 <= p) for (let y = f; y < H - mb && lines.length < 80; y += p) if (y > mt) lines.push(y)
  const area = W - ml - mr > 0 && H - mt - mb > 0
  return (
    <figure className="sh-draw" aria-label={t('mg.sh.drawing', { w: W, h: H })}>
      <svg viewBox={`-4 -4 ${W + 8} ${H + 8}`} role="img" aria-hidden>
        <rect x={0} y={0} width={W} height={H} rx={1.5} className="sh-sheet" />
        {picture && <image href={picture} x={0} y={0} width={W} height={H} preserveAspectRatio="none" />}
        {area && <rect x={ml} y={mt} width={W - ml - mr} height={H - mt - mb} className="sh-area" />}
        {lines.map((y) => <line key={y} x1={ml} x2={W - mr} y1={y} y2={y} className="sh-line" />)}
      </svg>
      <figcaption className="vh-mono">{W} × {H} mm</figcaption>
    </figure>
  )
}
