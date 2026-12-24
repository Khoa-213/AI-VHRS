import { useEffect, useState, type ReactNode } from 'react'
import { useStyledPreview } from '../../hooks/useStyledPreview'
import { useT } from '../../i18n'
import { getSketchInfo, sketchPreviewUrl } from '../../services/orderAi'
import { getInputFileUrl, type CanvasData, type Order, type OrderInput } from '../../services/orders'
import { customerSketchPageUrl, getCustomerSketchPages } from '../../services/workshop'
import { orientedBox, turn } from '../../utils/orientPhoto'
import './preview.css'

/**
 * The drawn strokes as a vector sheet. Coordinates are millimetres, so the viewBox is the sheet. `paper` is the chosen
 * paper's tone and `penMm` the chosen pen's stroke, so the drawing shows on the paper and in the pen the customer picked.
 */
export function StrokeSheet({ canvas, color = '#1b2440', label, paper, face, penMm }: { canvas: CanvasData; color?: string; label: string; paper?: string | null; face?: string | null; penMm?: number | null }) {
  // The flat picture of one sheet (`face_url`, the one the backend draws sketches on) when the paper has one, else its tone.
  const ground = face ? { background: `${paper ?? '#fbfaf5'} url("${face}") center / 100% 100% no-repeat` } : paper ? { background: paper } : {}
  const pts = canvas.strokes.flatMap((s) => s.points)
  const w = canvas.width_mm ?? Math.max(105, Math.ceil(Math.max(0, ...pts.map((p) => p.x)) + 10))
  const h = canvas.height_mm ?? Math.max(148, Math.ceil(Math.max(0, ...pts.map((p) => p.y)) + 10))
  return (
    <svg className="opv-svg" viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label} style={{ aspectRatio: `${w} / ${h}`, ...ground }}>
      {canvas.strokes.map((s, i) =>
        s.points.length > 1 ? (
          <polyline
            key={i}
            points={s.points.map((p) => `${p.x},${p.y}`).join(' ')}
            fill="none"
            stroke={color}
            strokeWidth={penMm && penMm > 0 ? penMm : 0.6}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ) : null,
      )}
    </svg>
  )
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
  const [x, y, cw, ch] = orientedBox(rotation, cropBox, w, h)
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
 * The words as the robot will write them, drawn by the backend: in the order's template, with its alignment, letter
 * height and layout (margins, placement, and the italic / underline / strikethrough spans), on the chosen paper, in the
 * chosen pen and ink (the paper's own size). A template the workshop has since switched off is no longer drawn: the
 * words are then shown as text, never a broken picture.
 */
function TemplatePicture({ order, input, alt }: { order: Order; input: OrderInput & { templateId: number; text: string }; alt: string }) {
  const t = useT()
  const { src } = useStyledPreview(
    input.templateId, input.text, input.alignment, input.fontSizeMm, input.layout ? JSON.stringify(input.layout) : null, 'A5',
    order.paperId, order.penId, order.inkId,
  )
  const [failed, setFailed] = useState<string | null>(null)
  if (!src) return <span className="opv-note">{t('opv.loading')}</span>
  if (failed === src) return <p className="opv-text">{input.text}</p>
  return <img className="opv-img" src={src} alt={alt} onError={() => setFailed(src)} />
}

/** One sheet of a stack of several, with its number under it (2026-12-09). A single sheet has no caption. */
function PageSheet({ n, total, children }: { n: number; total: number; children: ReactNode }) {
  const t = useT()
  if (total <= 1) return <>{children}</>
  return (
    <figure className="opv-sheet">
      {children}
      <figcaption className="vh-mono">{t('oa.page', { n, total })}</figcaption>
    </figure>
  )
}

/**
 * The pages of the sketch the customer sent with the order (`BE/docs/FE_API_GUIDE.md` 7z-20), drawn by the backend in the
 * order's paper, pen and ink, as object URLs. Read by the customer (`/orders/{id}/sketch`) or the workshop
 * (`/workshop/orders/{id}/customer-sketch`). Empty while loading, when there is none, or when reading it failed: the
 * customer's own input is shown then, as before.
 */
function useSentSketch(orderId: number, viewer: 'customer' | 'workshop' | undefined, skip: boolean): { urls: string[]; done: boolean } {
  const [pages, setPages] = useState<{ key: string; urls: string[] }>({ key: '', urls: [] })
  const key = viewer && !skip ? `${viewer}:${orderId}` : ''
  useEffect(() => {
    if (!key) return
    let live = true
    const made: string[] = []
    void (async () => {
      try {
        let urls: string[] = []
        if (viewer === 'workshop') {
          const n = await getCustomerSketchPages(orderId)
          if (n) urls = await Promise.all(Array.from({ length: n }, (_, i) => customerSketchPageUrl(orderId, i + 1)))
        } else {
          const info = await getSketchInfo(orderId)
          if (info?.pages) urls = await Promise.all(Array.from({ length: info.pages }, (_, i) => sketchPreviewUrl(orderId, info.revisionId, i + 1)))
        }
        made.push(...urls)
        if (live) setPages({ key, urls })
      } catch {
        if (live) setPages({ key, urls: [] })
      }
    })()
    return () => {
      live = false
      made.forEach((u) => URL.revokeObjectURL(u))
    }
  }, [key, orderId, viewer])
  return pages.key === key ? { urls: pages.urls, done: true } : { urls: [], done: !key }
}

interface Props {
  order: Order
  /** Sketch pages from the workshop. When present they replace the customer's own input. */
  sketchUrls?: string[]
  inkColor?: string | null
  /** The chosen paper's tone and pen stroke (mm), for a drawing shown before any sketch exists (Create Order). */
  paperTone?: string | null
  paperFace?: string | null
  penMm?: number | null
  /**
   * Who looks at a sent order: its sketch, drawn in the chosen materials, is shown instead of the plain sample of the
   * style. Left out while the order is being made (Create Order has its own sketch box).
   */
  viewer?: 'customer' | 'workshop'
}

/**
 * What the order will be written from: the workshop's sketch once there is one, else the sketch the customer sent (with
 * the photos it was restored from), else the customer's own input.
 */
export default function OrderPreview({ order, sketchUrls, inkColor, paperTone, paperFace, penMm, viewer }: Props) {
  const t = useT()
  const text = order.inputs.find((i) => i.kind === 'TEXT_CONTENT')
  const canvas = order.inputs.find((i) => i.kind === 'CANVAS')
  const originals = order.inputs.filter((i) => i.kind === 'ORIGINAL_IMAGE')
  const { urls: sent, done: sentRead } = useSentSketch(order.id, viewer, !!sketchUrls?.length)

  let body
  if (sketchUrls?.length) {
    body = sketchUrls.map((u, i) => (
      <PageSheet key={u} n={i + 1} total={sketchUrls.length}><img className="opv-img" src={u} alt={t('opv.sketch', { n: i + 1 })} /></PageSheet>
    ))
  } else if (sent.length) {
    body = [
      ...sent.map((u, i) => (
        <PageSheet key={u} n={i + 1} total={sent.length}><img className="opv-img" src={u} alt={t('opv.sent', { n: i + 1 })} /></PageSheet>
      )),
      // The customer sees one picture, the piece they will get (owner 2026-12-24): their original photos are not added.
      ...(viewer === 'customer' ? [] : originals.map((o) => <Original key={o.id} orderId={order.id} input={o} />)),
    ]
  } else if (viewer === 'customer' && !sentRead && originals.length) {
    body = <span className="opv-note">{t('opv.loading')}</span>   // not the photo first, then the sketch
  } else {
    const typed = text?.templateId && text.text
      ? <TemplatePicture key="t" order={order} input={{ ...text, templateId: text.templateId, text: text.text }} alt={t('opv.template')} />
      : text?.text ? <p key="t" className="opv-text">{text.text}</p> : null
    const drawn = canvas?.canvas ? <StrokeSheet key="c" canvas={canvas.canvas} color={inkColor ?? undefined} label={t('opv.drawing')} paper={paperTone} face={paperFace} penMm={penMm} /> : null
    const photos = originals.map((o) => <Original key={o.id} orderId={order.id} input={o} />)
    const parts = [typed, drawn, ...photos].filter(Boolean)
    body = parts.length ? parts : <span className="opv-note">{t('opv.empty')}</span>
  }
  return <div className="opv">{body}</div>
}
