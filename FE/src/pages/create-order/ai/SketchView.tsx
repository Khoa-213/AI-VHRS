import { useEffect, useRef, useState } from 'react'
import { ArrowsLeftRight } from '@phosphor-icons/react'
import { useT } from '../../../i18n'
import { selectionSize, sketchPreviewUrl, type AiSelection, type LoadUrl, type SketchInfo } from '../../../services/orderAi'
import SketchPicker from './SketchPicker'
import PaperPhoto from '../PaperPhoto'
import CloseUp from '../CloseUp'
import PaperLightbox, { type LightboxSheet } from '../../../components/ui/PaperLightbox'
import { orientedBox } from '../../../utils/orientPhoto'
import { getInputFileUrl, type OrderInput, type Paper } from '../../../services/orders'

/** A picture that needs the Bearer header, loaded as an object URL. `id` names what is shown, so another one never shows under it. */
export function BlobImage({ id, load, className, closeUp = false, ink = null, zoom = false, original = null }: {
  id: string; load: LoadUrl; className?: string; closeUp?: boolean; ink?: string | null
  /** A click opens the picture large (`PaperLightbox`). */
  zoom?: boolean
  /** The customer's photo this page was restored from: offered beside the sketch, to compare. */
  original?: { orderId: number; input: OrderInput } | null
}) {
  const t = useT()
  const [shown, setShown] = useState<{ id: string; src: string } | null>(null)
  const [failedId, setFailedId] = useState('')
  const [large, setLarge] = useState<LightboxSheet[] | null>(null)
  const [fetching, setFetching] = useState(false)
  const [compareFailed, setCompareFailed] = useState(false)
  const picture = useRef<HTMLImageElement>(null)

  useEffect(() => {
    let made: string | null = null
    let live = true
    load()
      .then((u) => {
        made = u
        if (live) setShown({ id, src: u })
        else URL.revokeObjectURL(u)
      })
      .catch(() => live && setFailedId(id))
    return () => {
      live = false
      if (made) URL.revokeObjectURL(made)
    }
    // `load` is a new function every render; `id` says when the picture is another one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  // A picture of another version is never shown for this one: it is the previous one until the new one arrives.
  // While another picture loads (a new paper, pen or ink) the previous one is dimmed, so the change is seen to be on its way.
  const src = shown?.src ?? null
  const cls = [className, shown && shown.id !== id ? 'is-stale' : ''].filter(Boolean).join(' ') || undefined
  if (failedId === id) return <span className="co-hint oa-img-state">{t('oa.imgFailed')}</span>
  if (!src) return <span className="co-hint oa-img-state" aria-busy="true">{t('oa.imgLoading')}</span>
  const sketchSheet = (): LightboxSheet => {
    const el = picture.current
    const aspect = el?.naturalWidth && el.naturalHeight ? el.naturalWidth / el.naturalHeight : 0.707
    return { key: 'sketch', src, alt: t('oa.imgAlt'), label: t('oa.sketchTitle'), from: el, aspect, tilt: 2.4 }
  }

  // The photo flies out of the link that asked for it, the sketch out of its small picture; they land side by side.
  const compare = async (link: HTMLElement) => {
    if (!original || fetching) return
    setFetching(true)
    setCompareFailed(false)
    try {
      const { orderId, input } = original
      const url = input.fileUrl ?? (await getInputFileUrl(orderId, input.id))
      const [w, h] = await naturalSize(url)
      const box = orientedBox(input.rotation, input.cropBox, w, h)
      setLarge([
        { key: 'photo', src: url, alt: t('opv.original'), label: t('opv.original'), from: link, aspect: box[2] / box[3], photo: { w, h, rotation: input.rotation, box }, tilt: -3 },
        sketchSheet(),
      ])
    } catch {
      setCompareFailed(true)
    } finally {
      setFetching(false)
    }
  }

  const img = <img ref={picture} className={cls} src={src} alt={t('oa.imgAlt')} aria-busy={shown?.id !== id || undefined} />
  const canCompare = !!original && original.input.mime !== 'application/pdf'
  return (
    <>
      {zoom ? (
        <button type="button" className="oa-view-zoom" aria-label={t('oa.openSketch')} title={t('oa.openSketch')} onClick={() => setLarge([sketchSheet()])}>
          {img}
        </button>
      ) : img}
      {(closeUp || canCompare) && (
        <div className="oa-links">
          {closeUp && <CloseUp src={src} ink={ink} />}
          {canCompare && (
            <div className="co-closeup">
              <button
                type="button"
                className="co-closeup-link"
                aria-haspopup="dialog"
                aria-busy={fetching || undefined}
                onClick={(e) => void compare(e.currentTarget)}
              >
                <ArrowsLeftRight size={15} weight="bold" aria-hidden="true" />
                <span>{t(fetching ? 'oa.compareLoading' : 'oa.compare')}</span>
              </button>
            </div>
          )}
        </div>
      )}
      {compareFailed && <span className="co-hint" role="status">{t('oa.compareFailed')}</span>}
      {large && <PaperLightbox sheets={large} onClose={() => setLarge(null)} />}
    </>
  )
}

/** The size of a picture once loaded (a signed link: no CORS needed to read its size). */
function naturalSize(url: string): Promise<[number, number]> {
  return new Promise((ok, fail) => {
    const im = new Image()
    im.onload = () => (im.naturalWidth && im.naturalHeight ? ok([im.naturalWidth, im.naturalHeight]) : fail(new Error('empty')))
    im.onerror = () => fail(new Error('load'))
    im.src = url
  })
}

/**
 * One page of one sketch revision. The backend draws it in the order's paper, pen and ink of the moment, so `look` (those
 * materials) is part of what the picture is: another paper, pen or ink asks for it again, on the same revision.
 */
export function SketchImage({ orderId, revisionId, page = 1, look = '', className, closeUp = false, ink = null, zoom = false, original = null }: {
  orderId: number; revisionId: number; page?: number; look?: string; className?: string; closeUp?: boolean; ink?: string | null; zoom?: boolean
  original?: OrderInput | null
}) {
  return (
    <BlobImage
      id={`${orderId}-${revisionId}-${page}-${look}`}
      load={() => sketchPreviewUrl(orderId, revisionId, page)}
      className={className}
      closeUp={closeUp}
      ink={ink}
      zoom={zoom}
      original={original ? { orderId, input: original } : null}
    />
  )
}

/**
 * The sketch the order will be sent with, in the preview box beside the form. Follows the order's current revision (never a
 * proposal that is not applied). With `selection` the customer can pick parts of it for the assistant.
 */
export default function SketchView({ orderId, sketch, look, redrawing = false, paper, selection, onSelection, pickLocked = false, outdatedKey = 'oa.outdated', notices = true, closeUp = false, ink = null, photos }: {
  orderId: number
  sketch: SketchInfo
  /** The order's saved paper, pen and ink (`sketchLook`): the picture is asked for again when they change. */
  look?: string
  /** The sketch is being drawn again after a change of the words, the photos or the paper size. */
  redrawing?: boolean
  paper?: Pick<Paper, 'name' | 'imageUrl'> | null
  /** Offered only while the assistant is on. */
  selection?: AiSelection
  onSelection?: (s: AiSelection) => void
  /** The assistant is working or a proposal waits: the pick would apply to a sketch that is about to change. */
  pickLocked?: boolean
  /** What the notice says when the order changed after this drawing (upload mode speaks of the photos). */
  outdatedKey?: string
  /** False when the caller says "drawing again" / "out of date" itself, outside the picture (the preview box beside the form). */
  notices?: boolean
  /** A close-up of the writing under the page (the small preview box), so the pen's line and the ink show. */
  closeUp?: boolean
  /** The ink's colour (#RRGGBB): the close-up finds the writing by it, not the paper's printed pattern. */
  ink?: string | null
  /** Upload mode: the customer's photos (photo n became page n), to compare with the restoration. */
  photos?: OrderInput[]
}) {
  const t = useT()
  const [page, setPage] = useState(1)
  const [picking, setPicking] = useState(false)
  const at = Math.min(page, sketch.pages)
  const picked = selection ? selectionSize(selection) : 0
  const canPick = !!selection && !!onSelection && sketch.document.some((p) => p.strokes.length > 0)

  return (
    <div className="oa-view">
      <SketchImage orderId={orderId} revisionId={sketch.revisionId} page={at} look={look} className="oa-view-img" closeUp={closeUp} ink={ink} zoom
        original={photos?.length ? photos[Math.min(at, photos.length) - 1] : null} />
      {sketch.pages > 1 && (
        <div className="oa-pager">
          <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={at <= 1} aria-label={t('oa.prevPage')} onClick={() => setPage(at - 1)}>‹</button>
          <span className="vh-mono">{t('oa.page', { n: at, total: sketch.pages })}</span>
          <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={at >= sketch.pages} aria-label={t('oa.nextPage')} onClick={() => setPage(at + 1)}>›</button>
        </div>
      )}
      {canPick && (
        <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={pickLocked} onClick={() => setPicking(true)}>
          {picked ? t('oa.pick.openN', { n: picked }) : t('oa.pick.open')}
        </button>
      )}
      {notices && redrawing && <span className="co-hint" role="status" aria-busy="true">{t('oa.redrawing')}</span>}
      {notices && !redrawing && sketch.inputsChanged && <span className="oa-stale" role="status">{t(outdatedKey)}</span>}
      <PaperPhoto paper={paper} />
      {picking && selection && onSelection && (
        <SketchPicker sketch={sketch} selection={selection} onChange={onSelection} onClose={() => setPicking(false)} />
      )}
    </div>
  )
}

