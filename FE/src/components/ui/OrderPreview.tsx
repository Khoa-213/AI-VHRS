import { useEffect, useState } from 'react'
import { useT } from '../../i18n'
import { getInputFileUrl, templatePreviewUrl, type CanvasData, type Order, type OrderInput } from '../../services/orders'
import './preview.css'

/** The drawn strokes as a vector sheet. Coordinates are millimetres, so the viewBox is the sheet. */
export function StrokeSheet({ canvas, color = '#1b2440', label }: { canvas: CanvasData; color?: string; label: string }) {
  const pts = canvas.strokes.flatMap((s) => s.points)
  const w = canvas.width_mm ?? Math.max(105, Math.ceil(Math.max(0, ...pts.map((p) => p.x)) + 10))
  const h = canvas.height_mm ?? Math.max(148, Math.ceil(Math.max(0, ...pts.map((p) => p.y)) + 10))
  return (
    <svg className="opv-svg" viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label} style={{ aspectRatio: `${w} / ${h}` }}>
      {canvas.strokes.map((s, i) =>
        s.points.length > 1 ? (
          <polyline
            key={i}
            points={s.points.map((p) => `${p.x},${p.y}`).join(' ')}
            fill="none"
            stroke={color}
            strokeWidth={0.6}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ) : null,
      )}
    </svg>
  )
}

/** The SVG transform that puts a `w` x `h` picture turned clockwise by `rotation` into the box [0, W] x [0, H]. */
function turn(rotation: number, w: number, h: number): string {
  if (rotation === 90) return `translate(${h} 0) rotate(90)`
  if (rotation === 180) return `translate(${w} ${h}) rotate(180)`
  if (rotation === 270) return `translate(0 ${w}) rotate(-90)`
  return ''
}

/**
 * The photo as the order uses it: turned first, then cut to the crop box, as the backend does (`_apply_orientation`). The
 * box is in the turned picture, as fractions (0..1) or as pixels. Drawn with SVG, so the signed link needs no CORS.
 */
function OrientedPhoto({ url, rotation, cropBox, alt }: { url: string; rotation: number; cropBox: Record<string, unknown> | null; alt: string }) {
  const [size, setSize] = useState<{ url: string; w: number; h: number } | null>(null)
  useEffect(() => {
    let live = true
    const img = new Image()
    img.onload = () => live && setSize({ url, w: img.naturalWidth, h: img.naturalHeight })
    img.src = url
    return () => {
      live = false
    }
  }, [url])
  const known = size?.url === url ? size : null
  if (!known || (!rotation && !cropBox)) return <img className="opv-img" src={url} alt={alt} />
  const { w, h } = known
  const quarter = rotation === 90 || rotation === 270
  const W = quarter ? h : w
  const H = quarter ? w : h
  let [x, y, cw, ch] = [0, 0, W, H]
  const box = cropBox ? ['x', 'y', 'w', 'h'].map((k) => Number(cropBox[k])) : null
  if (box && box.every(Number.isFinite)) {
    const frac = Math.max(...box) <= 1
    x = Math.max(0, frac ? box[0] * W : box[0])
    y = Math.max(0, frac ? box[1] * H : box[1])
    cw = Math.min(W - x, frac ? box[2] * W : box[2])
    ch = Math.min(H - y, frac ? box[3] * H : box[3])
  }
  if (cw < 8 || ch < 8) [x, y, cw, ch] = [0, 0, W, H]
  return (
    <svg className="opv-svg" viewBox={`${x} ${y} ${cw} ${ch}`} role="img" aria-label={alt} style={{ aspectRatio: `${cw} / ${ch}` }}>
      <image href={url} width={w} height={h} transform={turn(rotation, w, h)} />
    </svg>
  )
}

/** A photo or PDF the customer uploaded, through a temporary link. PDFs have no thumbnail. */
function Original({ orderId, input }: { orderId: number; input: OrderInput }) {
  const t = useT()
  const [url, setUrl] = useState<string | null>(input.fileUrl)
  const pdf = input.mime === 'application/pdf'
  useEffect(() => {
    // The workshop endpoints send the link with the input; the customer asks for one.
    if (pdf || input.fileUrl) return
    let live = true
    getInputFileUrl(orderId, input.id).then((u) => live && setUrl(u)).catch(() => undefined)
    return () => {
      live = false
    }
  }, [orderId, input.id, input.fileUrl, pdf])
  if (pdf) {
    return input.fileUrl
      ? <a className="vh-link" href={input.fileUrl} target="_blank" rel="noreferrer">{t('wk.openPdf')}</a>
      : <span className="opv-note">{t('opv.pdf')}</span>
  }
  return url
    ? <OrientedPhoto url={url} rotation={input.rotation} cropBox={input.cropBox} alt={t('opv.original')} />
    : <span className="opv-note">{t('opv.loading')}</span>
}

/**
 * The words in the order's template, drawn by the backend. A template the workshop has since switched off is no longer
 * drawn (`404 TEMPLATE_NOT_FOUND`): the words are then shown as text, never a broken picture.
 */
function TemplatePicture({ templateId, text, alt }: { templateId: number; text: string; alt: string }) {
  const src = templatePreviewUrl(templateId, text)
  const [failed, setFailed] = useState<string | null>(null)
  if (failed === src) return <p className="opv-text">{text}</p>
  return <img className="opv-img" src={src} alt={alt} onError={() => setFailed(src)} />
}

interface Props {
  order: Order
  /** Sketch pages from the workshop. When present they replace the customer's own input. */
  sketchUrls?: string[]
  inkColor?: string | null
}

/** What the order will be written from: the workshop's sketch once there is one, else the customer's own input. */
export default function OrderPreview({ order, sketchUrls, inkColor }: Props) {
  const t = useT()
  const text = order.inputs.find((i) => i.kind === 'TEXT_CONTENT')
  const canvas = order.inputs.find((i) => i.kind === 'CANVAS')
  const originals = order.inputs.filter((i) => i.kind === 'ORIGINAL_IMAGE')

  let body
  if (sketchUrls?.length) {
    body = sketchUrls.map((u, i) => <img key={u} className="opv-img" src={u} alt={t('opv.sketch', { n: i + 1 })} />)
  } else {
    const typed = text?.templateId && text.text
      ? <TemplatePicture key="t" templateId={text.templateId} text={text.text} alt={t('opv.template')} />
      : text?.text ? <p key="t" className="opv-text">{text.text}</p> : null
    const drawn = canvas?.canvas ? <StrokeSheet key="c" canvas={canvas.canvas} color={inkColor ?? undefined} label={t('opv.drawing')} /> : null
    const photos = originals.map((o) => <Original key={o.id} orderId={order.id} input={o} />)
    const parts = [typed, drawn, ...photos].filter(Boolean)
    body = parts.length ? parts : <span className="opv-note">{t('opv.empty')}</span>
  }
  return <div className="opv">{body}</div>
}
