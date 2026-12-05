import { useEffect, useState } from 'react'
import { useT } from '../../i18n'
import { errText, orderErrorKey } from '../../services/orders'
import './style-preview.css'

/** A sentence written with a handwriting style (`POST .../preview`): strokes in mm of the block, top-left 0,0. */
export interface StylePreviewData { text: string; missing: string[]; widthMm: number; heightMm: number; strokes: [number, number][][] }

/** The strokes of a written sentence, on a plain sheet. */
export function StyleStrokes({ data, className = '' }: { data: StylePreviewData; className?: string }) {
  return (
    <svg className={`spv-paper ${className}`.trim()} viewBox={`0 0 ${data.widthMm} ${data.heightMm}`} role="img" aria-label={data.text}>
      {data.strokes.map((s, i) => <polyline key={i} points={s.map((p) => `${p[0]},${p[1]}`).join(' ')} />)}
    </svg>
  )
}

/**
 * "Write a sentence with this handwriting": the customer while writing the sheet, the Manager before approving. The strokes
 * are the backend's composition, the same as an order's; nothing is drawn with a web font.
 */
type Load = (text: string) =>
  Promise<StylePreviewData>
interface Props { load: Load; auto?: boolean }

export default function StylePreview({ load, auto = false }: Props) {
  const t = useT()
  const [text, setText] = useState('')
  const [data, setData] = useState<StylePreviewData | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const run = async (value: string) => {
    setBusy(true)
    setErr('')
    try {
      setData(await load(value))
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (auto) void run('')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auto])

  return (
    <div className="spv">
      <form className="spv-row" onSubmit={(e) => { e.preventDefault(); void run(text) }}>
        <input value={text} maxLength={200} placeholder={t('hs.pv.ph')} aria-label={t('hs.pv.title')} onChange={(e) => setText(e.target.value)} />
        <button type="submit" disabled={busy}>{t(busy ? 'hs.pv.busy' : 'hs.pv.go')}</button>
      </form>
      {err && <p className="spv-err" role="alert">{err}</p>}
      {data && (
        <>
          {data.strokes.length > 0 && <StyleStrokes data={data} />}
          {!!data.missing.length && <p className="spv-note">{t('hs.pv.missing', { list: data.missing.join(' ') })}</p>}
        </>
      )}
    </div>
  )
}
