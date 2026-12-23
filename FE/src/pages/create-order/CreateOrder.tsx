import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import CustomerFrame from '../../components/layout/CustomerFrame'
import OrderPreview from '../../components/ui/OrderPreview'
import { useAsync } from '../../hooks/useAsync'
import { useDebounced } from '../../hooks/useDebounced'
import { useStyledPreview } from '../../hooks/useStyledPreview'
import { useSaveQueue } from '../../hooks/useSaveQueue'
import { useLang, useT, useTn } from '../../i18n'
import { Link, navigate, orderPath } from '../../router/router'
import {
  ACCEPTED_UPLOADS, MAX_UPLOAD_MB, UPLOAD_PICKER_ACCEPT, prepareUpload, createOrder, deleteInput, editPhoto, estimate, getAiPhotoCheckInfo, getInks, getOrder, getPapers, getPens, getTemplates,
  incompleteFields, orderErrorKey, patchOrder, photoAiAnswered, photoBlocking, photoIssues, provideInfo, putText, submitOrder, uploadOriginal,
  type Alignment, type CropBox, type Estimate, type Order, type OrderPatch, type OrderType, type SheetSize, type TextLayout, errText } from '../../services/orders'
import { useUser } from '../../store/store'
import type { InputMode } from '../../types'
import { fmt } from '../../utils/format'
import { ApiError } from '../../services/api'
import { aiStatus, emptySelection, getSketchInfo, redrawSketch, sketchDrawn, type AiSelection, type SketchInfo } from '../../services/orderAi'
import { getMyStyles, previewStyle as writeWithStyle } from '../../services/styles'
import { StyleStrokes, type StylePreviewData } from '../../components/handwriting/StylePreview'
import { draftPathFor, drawPathFor } from './draft'
import { ArrowLeft, Camera, PencilSimpleLine, Sparkle, Storefront, TextAa, User, type Icon } from '@phosphor-icons/react'
import OrderAssistant from './ai/OrderAssistant'
import AiPolicyDialog from './ai/AiPolicyDialog'
import SketchView from './ai/SketchView'
import PaperPhoto, { PaperThumb } from './PaperPhoto'
import PhotoRow from './PhotoRow'
import { RestoreProgress } from './RestoreProgress'
import TemplateCard from './TemplateCard'
import QuickTextStyle from './QuickTextStyle'
import EstimateTicket from './EstimateTicket'
import CloseUp from './CloseUp'
import PreviewPager from './PreviewPager'
import PaperShelf from './PaperShelf'
import PenShelf from './PenShelf'
import InkShelf from './InkShelf'
import PlaceSettings from './PlaceSettings'
import Shelf from './Shelf'
import TextStyleBar from './TextStyleBar'
import { DEFAULT_PLACE, hasParagraphs, layoutWithPlace, placeFromLayout, placeKey, type Place } from './textPlace'
import { length as textLength, remapSpans, spansForApi, spansFromLayout, spansKey, type Span } from './textSpans'
import { openAuth } from '../../store/authDialog'
import Header from '../landing/components/Header'
import fr3Arm from '../../assets/fr3-arm.png'
import '../landing/landing.css'
import '../landing/landing-redesign.css'
import './create-order.css'
import './order-entry.css'
import { customerNotes, sketchNote } from '../../utils/sketchNotes'
import { photoConsentText } from '../../utils/serverWords'
import { RestoreHow } from './RestoreHow'
import './co-home.css'
import './ai/order-ai.css'
import './co-top.css'

const MODES: InputMode[] = ['text', 'upload', 'draw']
/** What the assistant works from: typed words (a template order) or photos of handwriting (a restoration order). It does not draw on the canvas. */
const AI_MODES: InputMode[] = ['text', 'upload']
/** The picture on each source card. */
const MODE_ICONS: Record<InputMode, Icon> = { text: TextAa, upload: Camera, draw: PencilSimpleLine }
function ModeIcon({ mode }: { mode: InputMode }) {
  const Picture = MODE_ICONS[mode]
  return <Picture weight="duotone" />
}
const STEPS = ['co.step.0', 'co.step.1', 'co.step.2']
const MAX_QTY = 10000

/** The order type of a mode; typed words written with the customer's own approved handwriting (`styleId`) are an OT-2 order. */
const typeOf = (m: InputMode, styleId: number | null = null): OrderType =>
  m === 'upload' ? 'OT1_COPY_RESTORE' : m === 'text' && styleId ? 'OT2_LEARNED_STYLE' : 'OT3_TEMPLATE'

function initialMode(): InputMode | null {
  const m = /mode=(text|upload|draw)/.exec(window.location.hash)
  return (m?.[1] as InputMode | undefined) ?? null
}

/** Same shell as the homepage (floating navbar, one rounded surface), without the footer: this is the order flow. */
function Frame({ children, narrow = false }: { children: ReactNode; narrow?: boolean }) {
  return (
    <CustomerFrame label="Create Order" narrow={narrow} footer={false}>{children}</CustomerFrame>
  )
}

/** A layout with the form's styles of parts of the text in place of the stored ones, cut to `text`. */
function withSpans(base: TextLayout | null | undefined, spans: Span[], text: string): TextLayout {
  const { spans: _stored, ...rest } = base ?? {}
  const list = spansForApi(spans, textLength(text))
  return list.length ? { ...rest, spans: list } : rest
}

/** What the autosave compares: the text input as the server has it, in the form's own terms. */
function savedKey(tx: { text: string | null; templateId: number | null; styleId: number | null; alignment: Alignment | null; fontSizeMm: number | null; layout: TextLayout | null } | undefined): string {
  const stored = spansFromLayout(tx?.layout, textLength(tx?.text ?? ''))
  return `${tx?.text ?? ''}|${tx?.templateId ?? null}|${tx?.styleId ?? null}|${tx?.alignment ?? null}|${tx?.fontSizeMm ? String(tx.fontSizeMm) : ''}|${placeKey(placeFromLayout(tx?.layout))}|${spansKey(stored)}`
}

/** The order is a draft on the server from the first thing the customer enters; every change is saved there. */
export default function CreateOrder({ orderId: given = null }: { orderId?: number | null }) {
  const t = useT()
  const tn = useTn()
  const lang = useLang()
  const user = useUser()

  const [order, setOrder] = useState<Order | null>(null)
  const orderRef = useRef<Order | null>(null)
  // AI check of photos (owner 2026-12-03, BE 7z-22): the box above the upload area. Ticked, the AI looks at each photo as
  // it is uploaded; the box is remembered for this order on this device only.
  const [aiPhotoInfo, setAiPhotoInfo] = useState<{ available: boolean; consentText: string; providers: string[] } | null>(null)
  const [aiPhotoOk, setAiPhotoOk] = useState(false)
  const aiPhotoOn = aiPhotoOk && !!aiPhotoInfo?.available
  const aiPhotoOkRef = useRef(false)
  useEffect(() => {
    aiPhotoOkRef.current = aiPhotoOn
  }, [aiPhotoOn])
  const [loading, setLoading] = useState(given !== null)
  const [step, setStep] = useState(0)
  const [maxStep, setMaxStep] = useState(0)
  const [mode, setMode] = useState<InputMode>(() => initialMode() ?? 'text')
  const [text, setText] = useState('')
  const [templateId, setTemplateId] = useState<number | null>(null)
  // OT-2 (7y): the customer's own approved handwriting the words are written with, instead of a template.
  const [styleId, setStyleId] = useState<number | null>(null)
  const [unsupported, setUnsupported] = useState<string[]>([])
  const [alignment, setAlignment] = useState<Alignment | null>(null)
  const [fontSize, setFontSize] = useState('')
  /** Where the text sits on the sheet: top / middle / bottom, the margins, the line spacing. */
  const [place, setPlace] = useState<Place>(DEFAULT_PLACE)
  /** Styles of parts of the text (italic, underline, strikethrough, a letter height of their own). */
  const [spans, setSpans] = useState<Span[]>([])
  const box = useRef<HTMLTextAreaElement | null>(null)
  const [paperId, setPaperId] = useState<number | null>(null)
  const [penId, setPenId] = useState<number | null>(null)
  const [inkId, setInkId] = useState<number | null>(null)
  const [suggest, setSuggest] = useState(false)
  const [qty, setQty] = useState(1)
  const [note, setNote] = useState('')
  const [err, setErr] = useState('')
  const [notice, setNotice] = useState('')
  const [closed, setClosed] = useState<InputMode[]>([])
  const [sizeFilter, setSizeFilter] = useState('')
  // Templates whose preview the backend refuses cannot be sketched either, so they are not offered.
  const [broken, setBroken] = useState<number[]>([])
  const [busy, setBusy] = useState(false)
  const [uploading, setUploading] = useState(0)
  const [est, setEst] = useState<Estimate | null>(null)
  // The AI assistant: on or off by the customer's choice; `aiBusy` keeps the form still while it works.
  // Create Order always opens on "By myself". The assistant opens only after the customer ticks the AI chat data policy,
  // asked again on every visit (owner decision 2026-11-24, Quang).
  const [wantAi, setWantAi] = useState(false)
  const [aiAccepted, setAiAccepted] = useState(false)
  const [policyOpen, setPolicyOpen] = useState(false)
  const [aiBusy, setAiBusy] = useState(false)
  const [sketch, setSketch] = useState<SketchInfo | null>(null)
  // What the customer picked on the sketch for the assistant; ids belong to one revision, so a new revision clears it.
  const [selection, setSelection] = useState<AiSelection>(emptySelection)
  // Upload mode: the customer asks the backend to restore the photos (OT-1 engine) and sees the result before sending.
  const [restoring, setRestoring] = useState(false)
  const [redrawing, setRedrawing] = useState(false)     // the page draws the sketch again by itself after a change
  // The photos (ids, rotation, crop) the shown restoration was drawn from; null when it was only read back from the server.
  const [restoredFor, setRestoredFor] = useState<string | null>(null)

  const aiState = useAsync(aiStatus, [])
  const aiAvailable = !!aiState.data?.available
  const aiMode = AI_MODES.includes(mode)
  const aiOn = aiMode && wantAi && aiAvailable
  // Until the status is known the form waits, so it does not flash and then give way to the assistant.
  const aiWait = aiMode && wantAi && aiState.loading
  // What the "AI / myself" switch shows: the assistant while it is on or still being checked.
  const aiPicked = aiOn || aiWait

  const papers = useAsync(getPapers, [])
  const myStyles = useAsync(async () => (user ? getMyStyles() : []), [user?.id])
  const templates = useAsync(getTemplates, [])
  // Each list says which paper (pen) it was loaded for. `useAsync` keeps the previous list while the next one loads, and the
  // checks below would then judge a new pen or ink against the old paper's (pen's) list: when the assistant changed pen and
  // ink together, its ink was dropped here and "only one ink" could even save another one over it.
  const pensQ = useAsync(async () => ({ key: paperId, list: await getPens(paperId) }), [paperId])
  const inksQ = useAsync(async () => ({ key: penId, list: penId ? await getInks(penId) : [] }), [penId])
  const pensFresh = pensQ.data?.key === paperId
  const inksFresh = inksQ.data?.key === penId
  const pens = { data: pensFresh ? pensQ.data!.list : null, loading: !pensFresh && !pensQ.error }
  const inks = { data: inksFresh ? inksQ.data!.list : null, loading: !inksFresh && !inksQ.error }

  // ---------- saving: one queue, so changes reach the server in the order they were made ----------

  // A save waits for the drawing of the sketch under way: the backend keeps the order locked for all of it (over a minute
  // for a restoration) and would refuse the save after 20 s (409 RESOURCE_BUSY), which left the next steps stuck.
  const { enqueue, idle, pending } = useSaveQueue(() => sketchDrawn(orderRef.current?.id))
  const creating = useRef<PromiseLike<Order> | null>(null)
  const loaded = useRef(false)
  const lastSaved = useRef<string>('')
  const wanted = useRef<OrderType>(typeOf(mode, styleId))
  wanted.current = typeOf(mode, styleId)

  const adopt = useCallback((o: Order) => {
    orderRef.current = o
    setOrder(o)
  }, [])

  /** The draft on the server. It is created the first time something has to be saved. */
  const ensure = useCallback(async () => {
    if (orderRef.current) return orderRef.current
    creating.current ??= createOrder(wanted.current, 1).then((o) => {
      adopt(o)
      navigate(draftPathFor(o.id), { replace: true })
      return o
    }).finally(() => {
      creating.current = null
    })
    return creating.current
  }, [adopt])

  const fail = (e: unknown) => {
    // The workshop can switch an order type off: its modes are then not offered any more.
    if (e instanceof ApiError && e.code === 'ORDER_TYPE_SUSPENDED') {
      const off: InputMode[] = wanted.current === 'OT1_COPY_RESTORE' ? ['upload'] : ['text', 'draw']
      setClosed((c) => [...new Set([...c, ...off])])
    }
    setErr(orderErrorKey(e))
  }

  const patch = useCallback((p: OrderPatch) => {
    setErr('')
    setNotice('')
    return enqueue(async () => {
      const o = await ensure()
      const fresh = await patchOrder(o.id, p)
      adopt({ ...fresh, inputs: orderRef.current?.inputs ?? o.inputs })
      // The backend resets the pen or the ink when a change makes them invalid: follow what it kept.
      const reset = fresh.warnings.filter((w) => w === 'PEN_RESET' || w === 'INK_RESET')
      if (p.paper_type_id !== undefined || reset.length) {
        setPenId(fresh.penId)
        setInkId(fresh.inkId)
      }
      if (reset.length) setNotice(reset.includes('PEN_RESET') ? 'warn.PEN_RESET' : 'warn.INK_RESET')
    }).then(undefined, fail)
  }, [adopt, enqueue, ensure])

  // ---------- loading an existing draft ----------

  useEffect(() => {
    if (given === (orderRef.current?.id ?? null)) return
    orderRef.current = null
    loaded.current = false
    lastSaved.current = ''
    setOrder(null)
    setStep(0)
    setMaxStep(0)
    setErr('')
    setEst(null)
    if (given === null) {
      setText(''); setSpans([]); setTemplateId(null); setStyleId(null); setAlignment(null); setFontSize('')
      setPaperId(null); setPenId(null); setInkId(null); setSuggest(false); setQty(1); setNote('')
      setLoading(false)
      return
    }
    setLoading(true)
    getOrder(given)
      .then((o) => {
        if (o.status !== 'DRAFT' && o.status !== 'NEED_INFO') {
          navigate(orderPath(o.id, 'review'), { replace: true })
          return
        }
        adopt(o)
        const tx = o.inputs.find((i) => i.kind === 'TEXT_CONTENT')
        setText(tx?.text ?? '')
        setTemplateId(tx?.templateId ?? null)
        setStyleId(o.type === 'OT2_LEARNED_STYLE' ? tx?.styleId ?? null : null)
        setAlignment(tx?.alignment ?? null)
        setFontSize(tx?.fontSizeMm ? String(tx.fontSizeMm) : '')
        setPlace(placeFromLayout(tx?.layout))
        setSpans(spansFromLayout(tx?.layout, textLength(tx?.text ?? '')))
        setPaperId(o.paperId); setPenId(o.penId); setInkId(o.inkId)
        setSuggest(o.workshopSuggest); setQty(o.quantity); setNote(o.note ?? '')
        setMode(initialMode() ?? (o.type === 'OT1_COPY_RESTORE' ? 'upload' : !tx && o.inputs.some((i) => i.kind === 'CANVAS') ? 'draw' : 'text'))
        // Go to the first step that still needs something.
        const hasContent = o.inputs.length > 0
        const hasMaterials = o.workshopSuggest || (o.paperId && o.penId && o.inkId)
        const s = hasContent ? (hasMaterials ? 2 : 1) : 0
        setStep(s)
        setMaxStep(s)
      })
      .catch((e) => {
        setErr(orderErrorKey(e))
      })
      .finally(() => setLoading(false))
  }, [given, adopt])

  // First template is the default, so typing text is enough to start a draft.
  useEffect(() => {
    const ok = templates.data?.find((x) => !broken.includes(x.id))
    if (templateId === null && ok) setTemplateId(ok.id)
    if (templateId !== null && broken.includes(templateId)) setTemplateId(ok?.id ?? null)
  }, [templates.data, templateId, broken])

  // A paper change can make the chosen pen or ink invalid.
  useEffect(() => {
    if (penId && pens.data && !pens.data.some((p) => p.id === penId)) {
      setPenId(null)
      setInkId(null)
    }
  }, [pens.data, penId])
  useEffect(() => {
    if (inkId && inks.data && !inks.data.some((i) => i.id === inkId)) setInkId(null)
  }, [inks.data, inkId])

  // ---------- text: saved shortly after the typing stops ----------

  /** The words changed in the box: the styles of parts of the text move with the characters that stayed. */
  const changeText = (next: string) => {
    setSpans((prev) => remapSpans(prev, text, next))
    setText(next)
  }

  const dText = useDebounced(text, 700)
  const dSize = useDebounced(fontSize, 700)
  const dPlace = useDebounced(place, 700)
  const textKey = `${dText}|${styleId ? null : templateId}|${styleId}|${alignment}|${dSize}|${placeKey(dPlace)}|${spansKey(spans)}`
  useEffect(() => {
    if (loading) return
    if (!loaded.current) {
      loaded.current = true
      lastSaved.current = savedKey(orderRef.current?.inputs.find((i) => i.kind === 'TEXT_CONTENT'))
    }
    // Wait until the typing has settled, so a value still on its way is never saved.
    if (text !== dText || fontSize !== dSize || place !== dPlace) return
    if (mode !== 'text' || !dText.trim() || (templateId === null && styleId === null) || textKey === lastSaved.current) return
    lastSaved.current = textKey
    setErr('')
    const size = Number(dSize)
    enqueue(async () => {
      const o = await ensure()
      const fields = { text_content: dText, template_id: styleId ? null : templateId, handwriting_style_id: styleId, alignment, font_size_mm: dSize && size > 0 ? size : null }
      // The placement and the styles of parts of the text are the text's layout, and a PUT replaces the whole layout.
      // The form keeps both itself (the styles follow the typing, `remapSpans`). Settings of single paragraphs, made by the
      // assistant or the studio, are numbered by paragraph: when the words changed, the text is saved first with
      // `keep_layout` so the backend carries them over, and the form's layout goes on top of what comes back.
      const stored = (orderRef.current ?? o).inputs.find((i) => i.kind === 'TEXT_CONTENT')
      let base = stored?.layout ?? null
      if (hasParagraphs(base) && stored?.text !== dText) base = (await putText(o.id, { ...fields, keep_layout: true })).layout
      const input = await putText(o.id, { ...fields, layout: layoutWithPlace(withSpans(base, spans, dText), dPlace) })
      const cur = orderRef.current ?? o
      adopt({ ...cur, inputs: [...cur.inputs.filter((i) => i.kind !== 'TEXT_CONTENT'), input] })
    }).then(undefined, (e: unknown) => {
      lastSaved.current = ''
      fail(e)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [textKey, mode, loading])

  // ---------- materials, quantity, note ----------

  // Owner 2026-12-21: a second press on the chosen paper, pen or ink takes it back (and what hangs on it: the pens shown
  // belong to the paper, the inks to the pen). `declined`: the pen / ink just taken back is not chosen again by the
  // "only one fits" rule below, or the press would seem to do nothing.
  const declined = useRef<{ pen: number | null; ink: number | null }>({ pen: null, ink: null })
  const pickPaper = (id: number) => {
    declined.current = { pen: null, ink: null }
    if (id === paperId) {
      setPaperId(null); setPenId(null); setInkId(null)
      void patch({ paper_type_id: null, pen_type_id: null, ink_color_id: null })
      return
    }
    // Only the paper is sent: the backend keeps a pen that still fits and clears one that does not.
    setPaperId(id)
    void patch({ paper_type_id: id })
  }
  const pickPen = (id: number, auto = false) => {
    if (id === penId && !auto) {
      declined.current = { pen: id, ink: null }
      setPenId(null); setInkId(null)
      void patch({ pen_type_id: null, ink_color_id: null })
      return
    }
    declined.current = { pen: null, ink: null }
    setPenId(id)
    setInkId(null)
    void patch({ pen_type_id: id, ink_color_id: null })
  }
  const pickInk = (id: number, auto = false) => {
    if (id === inkId && !auto) {
      declined.current.ink = id
      setInkId(null)
      void patch({ ink_color_id: null })
      return
    }
    declined.current.ink = null
    setInkId(id)
    void patch({ ink_color_id: id })
  }
  const clearMaterials = () => {
    if (!paperId && !penId && !inkId) return
    declined.current = { pen: null, ink: null }
    setPaperId(null); setPenId(null); setInkId(null)
    void patch({ paper_type_id: null, pen_type_id: null, ink_color_id: null })
  }
  /**
   * A paper, pen or ink picked on the cards under an assistant's answer. Pens come for the paper the assistant looked up, so a
   * pen (or its ink) can bring that paper with it: everything goes in one change of the order, never one per field, so the
   * pen the backend keeps after the paper is the one picked.
   */
  const pickFromChat = ({ paperId: pa, penId: pe, inkId: ik }: { paperId?: number; penId?: number; inkId?: number }) => {
    const change: OrderPatch = {}
    if (pa !== undefined && pa !== paperId) {
      change.paper_type_id = pa
      setPaperId(pa)
    }
    if (pe !== undefined && pe !== penId) {
      change.pen_type_id = pe
      change.ink_color_id = ik ?? null
      setPenId(pe)
      setInkId(ik ?? null)
    } else if (ik !== undefined && ik !== inkId) {
      change.ink_color_id = ik
      setInkId(ik)
    }
    if (Object.keys(change).length) void patch(change)
  }
  // Owner 2026-11-30: only one pen fits the paper (or one ink the pen): it is chosen at once, there is nothing to pick.
  // Not while "the workshop chooses the rest" is on, and never over a choice already made.
  const onlyPen = !loading && !suggest && !!paperId && !penId && !pens.loading && pens.data?.length === 1 ? pens.data[0].id : null
  const onlyInk = !loading && !suggest && !!penId && !inkId && !inks.loading && inks.data?.length === 1 ? inks.data[0].id : null
  useEffect(() => {
    if (onlyPen !== null && declined.current.pen !== onlyPen) pickPen(onlyPen, true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onlyPen])
  useEffect(() => {
    if (onlyInk !== null && declined.current.ink !== onlyInk) pickInk(onlyInk, true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onlyInk])
  // Only a press is sent, never the default: the mode is part of what the restoration is drawn from, so a value the customer
  // did not choose would mark a restoration already there as out of date.
  const [assistedPick, setAssistedPick] = useState<boolean | null>(null)
  const assisted = assistedPick ?? order?.restorationMode === 'ASSISTED'
  const pickRestoration = (on: boolean) => {
    if (on === assisted) return
    setAssistedPick(on)
    void patch({ restoration_mode: on ? 'ASSISTED' : 'FAITHFUL' }).then(() => setAssistedPick(null))   // then what the server kept
  }
  const toggleSuggest = (on: boolean) => {
    setSuggest(on)
    void patch({ workshop_suggest_materials: on })
  }

  const dQty = useDebounced(qty, 500)
  const dNote = useDebounced(note, 700)
  const sentQty = useRef<number | null>(null)
  const sentNote = useRef<string | null>(null)
  useEffect(() => {
    if (loading || qty !== dQty || note !== dNote) return
    const o = orderRef.current
    sentQty.current ??= o?.quantity ?? 1
    sentNote.current ??= o?.note ?? ''
    const p: OrderPatch = {}
    if (dQty !== sentQty.current) { p.quantity = dQty; sentQty.current = dQty }
    if (dNote !== sentNote.current) { p.customer_note = dNote.trim() ? dNote : null; sentNote.current = dNote }
    if (Object.keys(p).length) void patch(p)
  }, [dQty, dNote, loading, patch])

  const clampQty = (n: number) => setQty(Math.max(1, Math.min(MAX_QTY, Math.round(n) || 1)))

  // ---------- AI assistant ----------

  /** Puts a server copy of the draft into the form without saving it back (the assistant changed it there). */
  const fill = useCallback((o: Order) => {
    adopt(o)
    const tx = o.inputs.find((i) => i.kind === 'TEXT_CONTENT')
    setText(tx?.text ?? '')
    setTemplateId(tx?.templateId ?? null)
    setAlignment(tx?.alignment ?? null)
    setFontSize(tx?.fontSizeMm ? String(tx.fontSizeMm) : '')
    setPlace(placeFromLayout(tx?.layout))
    setSpans(spansFromLayout(tx?.layout, textLength(tx?.text ?? '')))
    setPaperId(o.paperId); setPenId(o.penId); setInkId(o.inkId)
    setSuggest(o.workshopSuggest); setQty(o.quantity); setNote(o.note ?? '')
    // What is on screen is what the server has: the autosave must not send it back.
    lastSaved.current = savedKey(tx)
    sentQty.current = o.quantity
    sentNote.current = o.note ?? ''
  }, [adopt])

  /** After the assistant worked, or the sketch was undone or drawn again: load the draft and the sketch again. */
  const aiChanged = useCallback(async () => {
    const id = orderRef.current?.id
    if (!id) return
    try {
      await idle() // a save still on its way must not overwrite what the assistant just did
      const [o, s] = await Promise.all([getOrder(id), getSketchInfo(id)])
      fill(o)
      setSketch(s)
    } catch (e) {
      setErr(orderErrorKey(e))
    }
  }, [fill, idle])

  /** The draft the assistant works on; it is created when the first message is sent. */
  const ensureOrderId = useCallback(async () => {
    await idle()
    return (await enqueue(ensure)).id
  }, [enqueue, ensure, idle])

  const pickAi = (on: boolean) => setWantAi(on)

  const sketchRev = sketch?.revisionId ?? null
  useEffect(() => {
    setSelection(emptySelection())
  }, [sketchRev])

  // A draft that already has a sketch (made by the assistant earlier) shows it.
  const orderId = order?.id ?? null
  useEffect(() => {
    if (orderId === null) {
      setSketch(null)
      return
    }
    // Upload mode shows the restoration made earlier, with or without the assistant. Without the assistant the other modes
    // show their own preview, never a restoration drawn in upload mode.
    if (!aiAvailable && mode !== 'upload') {
      setSketch(null)
      return
    }
    let live = true
    getSketchInfo(orderId).then((s) => live && setSketch(s)).catch(() => undefined)
    return () => {
      live = false
    }
  }, [orderId, aiAvailable, mode])

  // ---------- content mode ----------

  /** Switches the input mode; false when the customer cancelled or the switch failed. */
  const chooseMode = async (m: InputMode): Promise<boolean> => {
    if (m === mode && m !== 'draw') return true
    setErr('')
    const next = typeOf(m, styleId)
    const cur = orderRef.current
    if (cur && cur.type !== next) {
      const stale = cur.inputs.filter((i) => (next === 'OT1_COPY_RESTORE' ? i.kind !== 'ORIGINAL_IMAGE' : i.kind === 'ORIGINAL_IMAGE'))
      if (stale.length && !window.confirm(t('co.switchWarn'))) return false
      setBusy(true)
      try {
        await enqueue(async () => {
          for (const i of stale) await deleteInput(cur.id, i.id)
          const o = await patchOrder(cur.id, { order_type: next })
          adopt({ ...o, inputs: cur.inputs.filter((i) => !stale.includes(i)) })
        })
      } catch (e) {
        fail(e)
        return false
      } finally {
        setBusy(false)
      }
    }
    setMode(m)
    if (m === 'draw') await openCanvas()
    return true
  }

  /** Writes the typed words with one of the customer's own approved styles (OT-2), or with a template again (null). */
  const chooseStyle = async (sid: number | null) => {
    if (sid === styleId) return
    setErr('')
    setUnsupported([])
    const next: OrderType = sid ? 'OT2_LEARNED_STYLE' : 'OT3_TEMPLATE'
    const cur = orderRef.current
    if (cur && cur.type !== next) {
      // An OT-2 order holds typed words (and sample photos), never a canvas drawing left from the drawing mode.
      const stale = next === 'OT2_LEARNED_STYLE' ? cur.inputs.filter((i) => i.kind === 'CANVAS') : []
      if (stale.length && !window.confirm(t('co.switchWarn'))) return
      setBusy(true)
      try {
        await enqueue(async () => {
          for (const i of stale) await deleteInput(cur.id, i.id)
          const o = await patchOrder(cur.id, { order_type: next })
          adopt({ ...o, inputs: cur.inputs.filter((i) => !stale.includes(i)) })
        })
      } catch (e) {
        fail(e)
        return
      } finally {
        setBusy(false)
      }
    }
    setStyleId(sid)
  }

  /** OT-2: draws the words in the customer's own handwriting (the workshop's engine) and shows the sketch under the form. */
  const previewStyle = async (auto = false) => {
    const id = orderRef.current?.id
    if (!id || !styleId || restoring) return
    setErr('')
    setUnsupported([])
    setRestoring(true)
    try {
      await idle()
      setSketch(await redrawSketch(id))
    } catch (e) {
      if (e instanceof ApiError && e.code === 'UNSUPPORTED_CHARS' && Array.isArray(e.details)) {
        setUnsupported([...new Set((e.details as { char?: string }[]).map((d) => d.char ?? '').filter(Boolean))])
        if (auto) return                               // the letters it lacks are listed; no error line on top
      }
      fail(e)
    } finally {
      setRestoring(false)
    }
  }

  // OT-2: the words in the customer's own strokes at once (`POST /styles/{id}/preview`, no paper), while the robot's sketch
  // on the chosen paper is drawn. A web font is never shown for a handwriting of their own.
  const [quick, setQuick] = useState<StylePreviewData | null>(null)
  useEffect(() => {
    if (mode !== 'text' || !styleId || !dText.trim()) {
      setQuick(null)
      return
    }
    let live = true
    writeWithStyle(styleId, dText.slice(0, 200)).then((d) => live && setQuick(d)).catch(() => live && setQuick(null))
    return () => {
      live = false
    }
  }, [mode, styleId, dText])

  // The first sketch in the customer's own hand is drawn by itself once the words are saved with the style; after that the
  // sketch follows the form (`drawnFrom` below). Each text is tried once, so letters the style lacks do not loop.
  const autoDrawn = useRef('')
  const storedTx = order?.inputs.find((i) => i.kind === 'TEXT_CONTENT')
  useEffect(() => {
    if (mode !== 'text' || !styleId || !order || sketch || restoring || aiBusy || pending > 0) return
    if (order.type !== 'OT2_LEARNED_STYLE' || storedTx?.styleId !== styleId || storedTx.text !== dText || !dText.trim()) return
    const key = `${order.id}|${styleId}|${dText}`
    if (autoDrawn.current === key) return
    autoDrawn.current = key
    void previewStyle(true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, styleId, order, sketch, restoring, aiBusy, pending, dText])
  const lacking = unsupported.length ? unsupported : quick?.missing ?? []

  /**
   * The first choice of step 1. The assistant works from typed words or from photos of handwriting, so it stays in either of
   * those modes; from the canvas it moves to the text mode.
   * "AI assistant" opens the data policy first; the chat opens once the customer ticks it.
   */
  const chooseHow = async (ai: boolean, accepted = aiAccepted) => {
    if (ai && !accepted) {
      setPolicyOpen(true)
      return
    }
    if (ai && !AI_MODES.includes(mode) && !(await chooseMode('text'))) return
    pickAi(ai)
  }

  const policyAccepted = () => {
    setAiAccepted(true)
    setPolicyOpen(false)
    void chooseHow(true, true)
  }

  /** Closed without ticking: back to (or staying on) "By myself". */
  const policyDeclined = () => {
    setPolicyOpen(false)
    pickAi(false)
  }

  /** The backend refused a message for want of consent (withdrawn or a new policy version). */
  const consentNeeded = () => {
    setAiAccepted(false)
    setPolicyOpen(true)
  }

  const openCanvas = async () => {
    setErr('')
    setBusy(true)
    try {
      wanted.current = 'OT3_TEMPLATE'
      const o = await enqueue(ensure)
      if (o.type !== 'OT3_TEMPLATE') await enqueue(async () => adopt({ ...(await patchOrder(o.id, { order_type: 'OT3_TEMPLATE' })), inputs: o.inputs }))
      navigate(drawPathFor(o.id))
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  /** Uploads photos of handwriting to the draft (it becomes a restoration order); returns how many were added. */
  const addFiles = async (files: FileList | File[] | null): Promise<number> => {
    if (!files?.length) return 0
    setErr('')
    let added = 0
    for (const picked of Array.from(files)) {
      const f = await prepareUpload(picked)
      if (!f || !ACCEPTED_UPLOADS.includes(f.type)) { setErr('err.fileType'); continue }
      if (f.size > MAX_UPLOAD_MB * 1024 * 1024) { setErr('err.fileTooLarge'); continue }
      setUploading((n) => n + 1)
      try {
        wanted.current = 'OT1_COPY_RESTORE'
        const input = await enqueue(async () => {
          const o = await ensure()
          if (o.type !== 'OT1_COPY_RESTORE') adopt({ ...(await patchOrder(o.id, { order_type: 'OT1_COPY_RESTORE' })), inputs: o.inputs })
          return uploadOriginal(o.id, f, aiPhotoOkRef.current)
        })
        const cur = orderRef.current
        if (cur) adopt({ ...cur, inputs: [...cur.inputs, input] })
        added += 1
      } catch (e) {
        fail(e)
      } finally {
        setUploading((n) => n - 1)
      }
    }
    return added
  }

  /**
   * Photos handed to the assistant in its own panel. They are the order's photos like those of the upload box, so a draft
   * that was about typed words becomes a restoration order first (with the usual warning when content would be removed).
   */
  const attachForAi = async (files: File[]): Promise<number> => {
    if (mode !== 'upload' && !(await chooseMode('upload'))) return 0
    return addFiles(files)
  }

  const removeInput = (id: number) => {
    const cur = orderRef.current
    if (!cur) return
    setErr('')
    enqueue(async () => {
      await deleteInput(cur.id, id)
      const now = orderRef.current ?? cur
      // A restoration belongs to its photos (owner 2026-12-20): with a photo gone it is put away at once, so the one
      // drawn next (by itself, from the photos that are left or the next one uploaded) never shows up under the old
      // picture and the old "restored with the AI" label.
      if (now.inputs.some((i) => i.id === id && i.kind === 'ORIGINAL_IMAGE') && modeRef.current === 'upload' && !aiOn) {
        setSketch(null)
        setRestoredFor(null)
      }
      adopt({ ...now, inputs: now.inputs.filter((i) => i.id !== id) })
    }).then(undefined, fail)
  }

  /** The server counts the letters again on the restoration it drew, so the draft (count, price) is read again after it. */
  const repriced = (id: number) => {
    enqueue(async () => {
      const fresh = await getOrder(id)
      if (orderRef.current?.id === id) adopt(fresh)
    }).then(undefined, () => undefined) // the restoration is there: a price that could not be read again is no error of it
  }

  const changePhoto = (id: number, change: { rotation_deg?: 0 | 90 | 180 | 270; crop_box?: CropBox | null }) => {
    const cur = orderRef.current
    if (!cur) return
    setErr('')
    enqueue(async () => {
      const input = await editPhoto(cur.id, id, change)
      // The photo was analysed again, so the character count and the price changed too.
      const fresh = await getOrder(cur.id)
      adopt({ ...fresh, inputs: fresh.inputs.map((i) => (i.id === input.id ? input : i)) })
    }).then(undefined, fail)
  }

  // ---------- estimate ----------

  const dTextForEst = useDebounced(text, 900)
  // The preview is only a picture, so it follows the typing more closely than the autosave does.
  const dPreview = useDebounced(text, 300)
  const sizeMm = Number(dSize)
  // The picture is the first page as the robot would write it: on the sheet of the chosen paper (A5 until one is chosen),
  // with the placement being edited. Styles stored on parts of the text only fit the text they were made for.
  const sheet: SheetSize = (['A4', 'A5', 'A6'] as const).find((s) => s === papers.data?.find((p) => p.id === paperId)?.size) ?? 'A5'
  const dPlaceView = useDebounced(place, 300)
  const storedText = order?.inputs.find((i) => i.kind === 'TEXT_CONTENT')
  // Paragraph settings only fit the text they were stored with; the styles of parts are the form's own, cut to the text drawn.
  const previewLayout = JSON.stringify(layoutWithPlace(withSpans(storedText?.text === dPreview ? storedText.layout : null, spans, dPreview.slice(0, 2000)), dPlaceView))
  // With materials chosen the picture is drawn on that paper, in that pen and ink, as the order's sketch (BE 7z-15).
  const { src: previewSrc, problem: previewProblem, page: previewPage, pages: previewPages, setPage: setPreviewPage } = useStyledPreview(mode === 'text' && !styleId ? templateId : null, dPreview, alignment, sizeMm > 0 ? sizeMm : null, previewLayout, sheet, paperId, penId, inkId)
  useEffect(() => {
    if (loading) return
    let live = true
    estimate({
      order_type: typeOf(mode),
      quantity: Math.max(1, dQty),
      paper_type_id: paperId, pen_type_id: penId, ink_color_id: inkId,
      ...(order ? { order_id: order.id } : { text: mode === 'text' ? dTextForEst || null : null }),
    })
      .then((r) => live && setEst(r))
      .catch(() => live && setEst(null))
    return () => {
      live = false
    }
    // The saved time changes whenever the server re-prices the draft.
  }, [loading, mode, dQty, paperId, penId, inkId, order?.id, order?.savedAt, dTextForEst, pending === 0]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!user) return
    let live = true
    getAiPhotoCheckInfo().then((i) => live && setAiPhotoInfo(i)).catch(() => live && setAiPhotoInfo(null))
    return () => {
      live = false
    }
  }, [user])
  const aiPhotoKey = order ? `vhrs-ai-photo-ok-${order.id}` : null
  useEffect(() => {
    if (!aiPhotoKey) return
    try {
      // Nothing stored for this order yet: the draft was just created by the first upload, and a box ticked before it
      // must stay ticked (2026-12-19: the tick was lost and the first photo went up without the AI check)
      const saved = localStorage.getItem(aiPhotoKey)
      if (saved === null) {
        if (aiPhotoOkRef.current) localStorage.setItem(aiPhotoKey, '1')
      } else setAiPhotoOk(saved === '1')
    } catch {
      /* no storage: the box starts unticked */
    }
  }, [aiPhotoKey])
  const tickAiPhoto = (on: boolean) => {
    setAiPhotoOk(on)
    try {
      if (aiPhotoKey) localStorage.setItem(aiPhotoKey, on ? '1' : '0')
    } catch {
      /* remembered for this visit only */
    }
  }

  // ---------- steps ----------

  const photos = order?.inputs.filter((i) => i.kind === 'ORIGINAL_IMAGE') ?? []
  const canvas = order?.inputs.find((i) => i.kind === 'CANVAS')
  // The backend restores JPG / PNG only: one PDF among the photos and the engine refuses the order (PDF_NOT_SUPPORTED_AI).
  const hasPdf = photos.some((p) => p.mime === 'application/pdf')
  // Photo gate (owner 2026-12-01): a photo the restoration cannot use stops the order until it is replaced.
  const blockedPhotos = photos.map((p, i) => ({ n: i + 1, codes: photoBlocking(p) })).filter((b) => b.codes.length > 0)
  const photoBlocked = blockedPhotos.length > 0
  const photoSig = photos.map((p) => `${p.id}:${p.rotation}:${JSON.stringify(p.cropBox)}`).join('|')
  const canRestore = !!order && !restoring && !redrawing && !busy && uploading === 0 && !hasPdf && !photoBlocked && photos.some((p) => p.quality !== null)
  // The server's own flag covers a reload; the local one covers photos changed in this visit.
  const restoreStale = !!sketch && !sketch.inputsChanged && restoredFor !== null && restoredFor !== photoSig

  /** Draws the working sketch from the photos (the same engine the workshop uses) and shows it under them. */
  const restore = async () => {
    const id = orderRef.current?.id
    if (!id || !canRestore) return
    const sig = photoSig
    setErr('')
    setRestoring(true)
    try {
      await idle() // an upload, rotation or crop still on its way must reach the server first
      // An upload order has no sketch edits of its own: edits left from another mode belong to content that is gone.
      setSketch(await redrawSketch(id, true))
      setRestoredFor(sig)
      repriced(id)
    } catch (e) {
      // Not the "server is waking up" line of the other calls: this one waited four minutes for the workshop's AI.
      if (e instanceof ApiError && e.code === 'TIMEOUT') setErr('co.restore.timeout')
      else fail(e)
    } finally {
      setRestoring(false)
    }
  }

  // Upload mode draws the restoration by itself once the photos are in and usable (owner 2026-12-01), as the text mode draws
  // its preview: the customer sees it in the chosen paper, pen and ink, and the order reaches the workshop with it (the
  // Staff's version 1 is the customer's sketch). Tried once per set of photos, so a failure is not retried in a loop; the
  // button draws it again. With the assistant the restoration is the assistant's turn.
  const autoRestoredFor = useRef<string | null>(null)
  // The restoration is about to be drawn by itself (the 800 ms before it starts): shown as working already, so the panel
  // does not flash "no restoration yet" between the upload and the bar.
  const autoPending = !aiOn && mode === 'upload' && !sketch && canRestore && !!photoSig && autoRestoredFor.current !== photoSig
  const working = restoring || redrawing || autoPending
  // Who is at it: the AI only took part for a photo it answered for when it was uploaded (box ticked).
  const aiInRestore = photos.some(photoAiAnswered)
  // One step at a time (owner 2026-12-21: a click while the photo was uploading or being restored was sent on top of that
  // work and the page looked frozen). While either runs, the AI box, the drop zone and every photo's tools are off and
  // say why under the pointer; they come back when the step ends.
  // The restoration already made is being drawn again because what it is drawn from changed (a paper of another size
  // or with printed lines, a rotation, a crop). Not called "restoring" (owner 2026-12-21: on Materials the page said
  // the photo was being restored after the restoration was there).
  const redrawOnly = redrawing && !restoring
  const photoLock = mode !== 'upload' ? null : uploading > 0 ? t('co.lock.uploading') : redrawOnly ? t('co.lock.redrawing') : working ? t('co.lock.restoring') : null
  // The same reason holds everything that would start another step on top of this one: the three ways to enter the
  // content, the assistant switch, Back, the step dots and Next; and, while the words are drawn in the customer's own
  // handwriting, the row that picks whose handwriting it is. Typing stays free: the sketch follows the words.
  const stepLock = photoLock ?? (mode === 'text' && styleId && restoring ? t('co.lock.drawing') : null)
  useEffect(() => {
    if (aiOn || mode !== 'upload' || sketch || !canRestore || !photoSig || autoRestoredFor.current === photoSig) return
    const timer = window.setTimeout(() => {
      autoRestoredFor.current = photoSig
      void restore()
    }, 800)
    return () => window.clearTimeout(timer)
    // `restore` is a new function every render; it reads the same values listed here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aiOn, mode, sketch, canRestore, photoSig])

  // The sketch follows the form. Paper, pen and ink only change how it looks: the picture is asked for again (`sketchLook`).
  // The words, their layout, the drawing, the photos (rotation, crop), how they are restored and the paper size change the strokes: once that change
  // is saved and the server says the sketch is out of date, it is drawn again. Strokes the customer or the assistant edited
  // are never thrown away (SKETCH_HAS_EDITS): the box then keeps the out-of-date notice and its own buttons. Upload mode draws
  // over edits, as "Preview restoration" does, because they belong to the photos it replaces.
  const sketchLook = order ? `${order.paperId ?? ''}.${order.penId ?? ''}.${order.inkId ?? ''}` : ''
  const drawnFrom = order
    ? JSON.stringify([order.type, order.type === 'OT1_COPY_RESTORE' ? order.restorationMode : null, order.paperId, order.inputs.map((i) => [
        i.id, i.kind, i.text, i.templateId, i.styleId, i.fontSizeMm, i.alignment, i.layout, i.canvas, i.rotation, i.cropBox, i.quality !== null,
      ])])
    : ''
  const hasSketch = sketch !== null
  const photoSigRef = useRef(photoSig)
  photoSigRef.current = photoSig
  const modeRef = useRef(mode)
  modeRef.current = mode
  useEffect(() => {
    const id = orderRef.current?.id
    if (!id || !hasSketch || !drawnFrom || aiBusy || restoring) return
    let live = true
    const timer = window.setTimeout(async () => {
      try {
        await idle()                                   // what was changed has to be on the server first
        if (!live) return
        const now = await getSketchInfo(id)
        if (!live || !now) return
        if (!now.inputsChanged) {
          setSketch((cur) => (cur && cur.revisionId === now.revisionId && cur.inputsChanged === now.inputsChanged ? cur : now))
          return
        }
        setRedrawing(true)
        const upload = modeRef.current === 'upload'
        const sig = photoSigRef.current
        try {
          const drawn = await redrawSketch(id, upload)
          if (upload) repriced(id)
          if (!live) return
          setSketch(drawn)
          if (upload) setRestoredFor(sig)
        } catch (e) {
          if (!live) return
          setSketch(now)                               // keeps the out-of-date notice
          if (!(e instanceof ApiError && e.code === 'SKETCH_HAS_EDITS')) setErr(orderErrorKey(e))
        }
      } catch {
        // reading the sketch failed: the box stays as it is, the next change tries again
      } finally {
        setRedrawing(false)
      }
    }, 800)
    return () => {
      live = false
      window.clearTimeout(timer)
    }
    // Runs when what the sketch is drawn from changed (`drawnFrom`), never on its own result.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawnFrom, hasSketch, aiBusy, restoring])
  const strokes = canvas?.canvas?.strokes.length ?? 0
  const materialsOk = suggest || !!(paperId && penId && inkId)

  const valid = (i: number) => {
    if (i === 0) return mode === 'text' ? text.trim().length > 0 && (templateId !== null || styleId !== null) : mode === 'upload' ? photos.length > 0 && !photoBlocked : strokes > 0
    if (i === 1) return materialsOk && qty >= 1
    return true
  }
  // The assistant's answers are applied as they come, so the form is only held while it works.
  const aiLocked = aiOn && aiBusy
  const ok = valid(step) && !busy && uploading === 0 && !aiBusy && !stepLock
  const hints = [
    stepLock ?? t(mode === 'upload' && photoBlocked ? 'co.hint0.photoBlocked' : aiOn
      ? (mode === 'upload' ? 'oa.hintPhoto' : 'oa.hint')
      : mode === 'text'
      ? (!text.trim() ? 'co.hint0.textEmpty' : 'co.hint0.textStyle')
      : mode === 'upload' ? 'co.hint0.upload' : 'co.hint0.draw'),
    stepLock ?? t(!materialsOk ? (!paperId ? 'co.hint1.paper' : !penId ? 'co.hint1.pen' : 'co.hint1.ink') : 'co.hint1.qty'),
    stepLock ?? (aiBusy ? t('oa.thinking') : ''),
  ]

  const goTo = (i: number) => {
    setStep(i)
    setMaxStep((m) => Math.max(m, i))
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const submit = async () => {
    setErr('')
    setBusy(true)
    try {
      await idle() // everything typed so far is saved first
      const o = await ensure()
      const mine = o.type === 'OT2_LEARNED_STYLE'                 // BR-23: the handwriting is the customer's to use
      const sent = o.status === 'NEED_INFO' ? await provideInfo(o.id, mine) : await submitOrder(o.id, mine)
      navigate(orderPath(sent.id, 'review'))
    } catch (e) {
      const fields = incompleteFields(e)
      if (fields.includes('inputs')) goTo(0)
      else if (fields.includes('materials')) goTo(1)
      else if (e instanceof ApiError && e.code === 'SKETCH_OUTDATED' && mode === 'text') {
        // The text or the paper changed after the assistant drew the sketch: the assistant panel can draw it again.
        if (aiAvailable) void chooseHow(true)
        goTo(0)
      }
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  const next = () => {
    if (!ok) return
    if (step < 2) goTo(step + 1)
    else void submit()
  }

  const openStep = (i: number) => (i <= maxStep ? goTo(i) : undefined)
  // The way back sits above each later step's title: the Back button at the foot of the page is far below a long form.
  const backTo = step > 0 && (
    <button type="button" className="co-backto" disabled={aiBusy || !!stepLock} title={stepLock ?? undefined} onClick={() => goTo(step - 1)}>
      <ArrowLeft size={14} weight="bold" aria-hidden="true" /> {t('co.backTo', { step: t(STEPS[step - 1]) })}
    </button>
  )

  // ---------- guards ----------

  if (!user) {
    return (
      <div className="lp-root order-entry">
        <Header />
        <main className="order-entry-hero" aria-labelledby="order-entry-title">
          <div className="order-entry-orbit" aria-hidden="true"><span /></div>
          <div className="order-entry-copy">
            <span className="order-entry-eyebrow">{t('lp.eyebrow')}</span>
            <h1 id="order-entry-title">{t('co.signInTitle')}</h1>
            <p>{t('co.signInBody')}</p>
            <div className="order-entry-buttons">
              <button type="button" className="order-entry-primary" onClick={() => openAuth('login')}>
                {t('nav.signIn')}<span aria-hidden="true">↗</span>
              </button>
              <button type="button" className="order-entry-secondary" onClick={() => openAuth('register')}>{t('reg.submit')}</button>
            </div>
          </div>
          <div className="order-entry-art" aria-hidden="true">
            <span className="order-entry-brand">AI-VHRS</span>
            <img src={fr3Arm} alt="" draggable={false} />
          </div>
          <div className="order-entry-footer"><span>AI-VHRS</span><span>{t('lp.eyebrow')}</span></div>
        </main>
      </div>
    )
  }
  if (user.role !== 'customer') {
    return (
      <Frame narrow>
        <div className="co-card co-card--msg">
          <h1 className="co-h1">{t('co.customerOnlyTitle')}</h1>
          <p className="co-lede">{t('co.customerOnlyBody')}</p>
        </div>
      </Frame>
    )
  }
  if (loading) {
    return (
      <Frame narrow>
        <p className="co-lede" role="status">{t('co.loading')}</p>
      </Frame>
    )
  }
  if (given !== null && !order) {
    return (
      <Frame narrow>
        <div className="co-card co-card--msg">
          <h1 className="co-h1">{t('np.title')}</h1>
          {err && <p className="lg-error" role="alert">{errText(t, err)}</p>}
          <Link to="/account/drafts" className="co-btn co-btn--solid">{t('co.toDrafts')}</Link>
        </div>
      </Frame>
    )
  }

  // ---------- view ----------

  const paper = papers.data?.find((p) => p.id === paperId)
  const pen = pens.data?.find((p) => p.id === penId)
  const ink = inks.data?.find((i) => i.id === inkId)
  const template = templates.data?.find((x) => x.id === templateId)
  const picked = [paper?.name, pen?.name, ink?.name].filter((x): x is string => !!x).map(tn).join(', ')
  const leftToWorkshop = [!paperId && t('co.paper'), !penId && t('co.pen'), !inkId && t('co.ink')].filter(Boolean).join(', ')
  const materialsLabel = suggest
    ? (!leftToWorkshop ? picked : picked ? t('co.sum.suggestRest', { picked }) : t('co.sum.suggest'))
    : picked || t('co.sum.notChosen')
  const charsLabel = est ? (est.charsMin === est.charsMax ? String(est.charsMax) : `${est.charsMin} – ${est.charsMax}`) : null
  const range = est ? (est.priceMin === est.priceMax ? fmt(est.priceMax) : `${fmt(est.priceMin)} – ${fmt(est.priceMax)}`) : '–'
  const saveLabel = pending > 0 || uploading > 0 ? t('co.saving') : order ? t('co.saved') : ''
  const rewrite = order?.status === 'NEED_INFO'

  const summary = [
    {
      k: t('co.sum.content'),
      v: mode === 'text'
        ? t('co.sum.textIn', { text: `${text.trim().slice(0, 48)}${text.trim().length > 48 ? '…' : ''}`, font: template ? tn(template.name) : '' })
        : mode === 'upload' ? t(photos.length === 1 ? 'co.sum.photo' : 'co.sum.photos', { n: photos.length }) : t('co.sum.drawn', { n: strokes }),
      to: 0,
    },
    ...(mode === 'upload' ? [{ k: t('co.mode.title'), v: t(assisted ? 'co.mode.assisted' : 'co.mode.faithful'), to: 0 }] : []),
    { k: t('co.sum.materials'), v: materialsLabel, to: 1 },
    { k: t('co.sum.qty'), v: t(qty > 1 ? 'co.pieces' : 'co.piece', { n: qty }), to: 1 },
    ...(note.trim() ? [{ k: t('co.sum.note'), v: note.trim(), to: 1 }] : []),
  ]

  return (
    <Frame>
      <div className={`co${aiOn ? ' co--ai' : ''}`}>
        {policyOpen && <AiPolicyDialog onAccepted={policyAccepted} onDecline={policyDeclined} />}
        <header className="co-head">
          <h1 className="co-h1">{t('co.h1')}</h1>
          <div className="co-head-row">
            <span className="co-progress">{t('co.progress', { n: step + 1, total: STEPS.length })}</span>
            {saveLabel && (
              <span className={`co-save-state${pending > 0 || uploading > 0 ? ' busy' : ''}`} role="status">
                <i aria-hidden="true" />{saveLabel}
              </span>
            )}
          </div>
        </header>

        {rewrite && order?.infoRequestNote && (
          <div className="co-callout" role="status">
            <b>{t('co.needInfo')}</b>
            <span>{order.infoRequestNote}</span>
          </div>
        )}

        <div className={`co-shell ${aiOn ? 'co-shell--ai' : 'co-shell--manual'}`}>
          <div className="co-main">
            <div className="co-steps">
              {STEPS.map((key, i) => {
                const cur = i === step
                const done = i <= maxStep && !cur
                return (
                  <button key={key} className={`co-step${cur ? ' cur' : done ? ' done' : ''}`} disabled={i > maxStep || aiBusy || (!cur && !!stepLock)} title={stepLock ?? undefined} aria-current={cur ? 'step' : undefined} onClick={() => openStep(i)}>
                    <span className="co-step-bar" />
                    <span className="co-step-label">
                      <span className="co-step-num">{done ? '✓' : i + 1}</span>
                      <span>{t(key)}</span>
                    </span>
                  </button>
                )
              })}
            </div>

            <div className="co-body">
              <fieldset className="co-lock" disabled={aiLocked}>
              {step === 0 && (
                <>
                  <div className="co-intro">
                    <h2 className="co-h2">{t('co.s1.title')}</h2>
                  </div>

                  <div className="co-how">
                    <div className="co-seg co-seg--how" role="radiogroup" aria-label={t('oa.who')} title={stepLock ?? undefined}>
                      <button type="button" role="radio" aria-checked={aiPicked} className={`co-how-ai${aiPicked ? ' on' : ''}`}
                        disabled={!aiAvailable || busy || aiBusy || !!stepLock} onClick={() => void chooseHow(true)}>
                        <Sparkle aria-hidden="true" weight="fill" className="co-how-icon" />
                        {t('oa.ai')}
                      </button>
                      <button type="button" role="radio" aria-checked={!aiPicked} className={!aiPicked ? 'on' : ''}
                        disabled={busy || aiBusy || !!stepLock} onClick={() => void chooseHow(false)}>
                        {t('oa.manual')}
                      </button>
                    </div>
                    {(aiState.loading || !aiAvailable) && (
                      <p className="co-how-hint" role="status">{aiState.loading ? t('oa.checking') : t('oa.unavailable')}</p>
                    )}
                  </div>

                  {aiPicked && (
                    <div className="co-tray co-tray--2 co-pick" role="radiogroup" aria-label={t('oa.from')} title={stepLock ?? undefined}>
                      {AI_MODES.map((m) => (
                        <button key={m} type="button" role="radio" aria-checked={mode === m} className={`co-opt${mode === m ? ' on' : ''}`}
                          disabled={busy || aiBusy || !!stepLock || closed.includes(m)} onClick={() => void chooseMode(m)}>
                          <span className="co-pick-icon" aria-hidden="true"><ModeIcon mode={m} /></span>
                          <span className="co-pick-text">
                            <span className="co-opt-name">{t(`oa.from.${m}`)}</span>
                            {closed.includes(m) && <span className="co-opt-sub">{t('co.modeClosed')}</span>}
                          </span>
                          <span className="co-pick-radio" aria-hidden="true" />
                        </button>
                      ))}
                    </div>
                  )}

                  {!aiPicked && (
                    <div className="co-tray co-tray--3 co-pick co-pick--stack" role="radiogroup" aria-label={t('co.s1.title')} title={stepLock ?? undefined}>
                      {MODES.map((m) => (
                        <button key={m} type="button" role="radio" aria-checked={mode === m} className={`co-opt${mode === m ? ' on' : ''}`}
                          disabled={busy || aiBusy || !!stepLock || closed.includes(m)} onClick={() => void chooseMode(m)}>
                          <span className="co-pick-icon" aria-hidden="true"><ModeIcon mode={m} /></span>
                          <span className="co-pick-text">
                            <span className="co-opt-name">{t(`co.mode.${m}`)}</span>
                            {closed.includes(m) && <span className="co-opt-sub">{t('co.modeClosed')}</span>}
                          </span>
                          <span className="co-pick-radio" aria-hidden="true" />
                        </button>
                      ))}
                    </div>
                  )}

                  {mode === 'text' && !aiOn && !aiWait && (
                    <>
                      <section className="co-sub" aria-labelledby="co-t1">
                        <div className="co-sub-head">
                          <span className="co-sub-n" aria-hidden="true">1</span>
                          <div>
                            <h3 id="co-t1" className="co-h3">{t('co.t.1')}</h3>
                            <p className="co-sub-hint">{t('co.t.1.sub')}</p>
                          </div>
                        </div>
                        <div className="co-field">
                          <textarea
                            ref={box}
                            className="co-text"
                            rows={5}
                            value={text}
                            maxLength={20000}
                            aria-label={t('co.message')}
                            aria-describedby="co-text-format-hint"
                            placeholder={t('co.placeholder')}
                            onChange={(e) => changeText(e.target.value)}
                          />
                          <div className="co-meta">
                            <span>{t('co.chars', { n: text.length })}</span>
                            <span>{est ? t('co.charsCounted', { min: est.charsMin, max: est.charsMax }) : ''}</span>
                          </div>
                          <p id="co-text-format-hint" className="co-fmt-selection-hint">
                            <strong>{t('co.fmt.selectionPurpose')}</strong>
                            <span>{t('co.fmt.selectionSteps')}</span>
                          </p>
                          {!!text.trim() && <TextStyleBar box={box} text={text} spans={spans} onChange={setSpans} />}
                          {previewProblem && <p className="lg-error co-preview-problem" role="alert">{previewProblem.code === 'FONT_TOO_LARGE' ? t('co.place.tooLarge', { size: sheet }) : errText(t, orderErrorKey(previewProblem))}</p>}
                          {!text.trim() && (
                            <div className="co-try">
                              <span>{t('co.try')}</span>
                              <div className="co-try-list">
                                {[1, 2, 3].map((n) => (
                                  <button key={n} type="button" className="co-example" onClick={() => changeText(t(`co.ex.${n}`))}>
                                    {t(`co.ex.${n}`)}
                                  </button>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      </section>

                      <section className="co-sub" aria-labelledby="co-t2">
                        <div className="co-sub-head">
                          <span className="co-sub-n" aria-hidden="true">2</span>
                          <div>
                            <h3 id="co-t2" className="co-h3">{t('co.t.2')}</h3>
                            <p className="co-sub-hint">{t('co.t.2.sub')}</p>
                          </div>
                        </div>
                        {!!myStyles.data?.length && (
                          <div className="co-src" role="group" aria-label={t('co.src.title')} title={stepLock ?? undefined}>
                            <span className="co-src-title">{t('co.src.title')}</span>
                            <div className="co-src-row">
                              <button type="button" className={`co-src-opt${!styleId ? ' on' : ''}`} disabled={busy || !!stepLock} onClick={() => void chooseStyle(null)}>{t('co.src.template')}</button>
                              {myStyles.data.map((s) => (
                                <button key={s.id} type="button" className={`co-src-opt${styleId === s.id ? ' on' : ''}`} disabled={busy || !!stepLock} onClick={() => void chooseStyle(s.id)}>
                                  {t('co.src.mine', { name: s.name })}
                                </button>
                              ))}
                            </div>
                          </div>
                        )}
                        {styleId && (
                          <section className="co-restore" aria-labelledby="co-src-h" aria-busy={restoring}>
                            <div className="co-restore-head">
                              <div className="co-restore-copy">
                                <h3 id="co-src-h" className="co-restore-title">{t('co.src.previewTitle')}</h3>
                                <p className="co-hint">{t(sketch ? 'co.src.ready' : 'co.src.intro')}</p>
                              </div>
                              <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={!order || !dText.trim() || restoring || busy} onClick={() => void previewStyle()}>
                                {t(restoring ? 'co.restore.working' : sketch ? 'co.src.previewAgain' : 'co.src.preview')}
                              </button>
                            </div>
                            {lacking.length > 0 && (
                              <p className="co-quality co-quality--block" role="alert">{t('co.src.unsupported', { chars: lacking.join(' ') })}</p>
                            )}
                            {restoring && <p className="co-hint" role="status">{t('co.restore.wait')}</p>}
                            {order && sketch && (
                              <div className="co-restore-stage">
                                <SketchView orderId={order.id} sketch={sketch} look={sketchLook} redrawing={redrawing} paper={paper} outdatedKey="oa.outdated" />
                              </div>
                            )}
                            <p className="co-hint">{t('co.src.right')}</p>
                          </section>
                        )}
                        <div role="group" aria-label={t('co.styleLabel')} hidden={!!styleId}>
                          {/* One row per kind of style (as the backend names them); "+N" opens the whole kind. */}
                          <Shelf
                            groups={[...new Set((templates.data ?? []).map((s) => s.kind))].map((kind) => ({
                              key: kind, label: t(`tpl.${kind}`), items: (templates.data ?? []).filter((s) => s.kind === kind),
                            }))}
                            tile={176}
                            peek={{ w: 132, h: 54 }}
                            keyOf={(s) => s.id}
                            isOn={(s) => s.id === templateId}
                            render={(s) => (
                              <TemplateCard
                                tile
                                template={s}
                                text={dText || t('co.fontSample')}
                                on={templateId === s.id}
                                onPick={() => setTemplateId(s.id)}
                                onBroken={() => setBroken((b) => (b.includes(s.id) ? b : [...b, s.id]))}
                                broken={broken.includes(s.id)}
                              />
                            )}
                          />
                          {templates.loading && <span className="co-hint">{t('co.loading')}</span>}
                          {!!templates.error && <span className="co-hint">{errText(t, orderErrorKey(templates.error))}</span>}
                        </div>
                      </section>

                      <section className="co-sub" aria-labelledby="co-t3">
                        <div className="co-sub-head">
                          <span className="co-sub-n" aria-hidden="true">3</span>
                          <div>
                            <h3 id="co-t3" className="co-h3">{t('co.t.3')}</h3>
                            <p className="co-sub-hint">{t('co.t.3.sub')}</p>
                          </div>
                        </div>

                        {/* Every setting has a default (2026-11-30); each is a small dropdown drawn as a sheet, so nothing long to fold away. */}
                        <PlaceSettings alignment={alignment} onAlignment={setAlignment} place={place} onPlace={setPlace} sheet={sheet} />

                        <div className="co-live" aria-live="polite">
                          {previewSrc ? (
                            <img className="co-live-img" src={previewSrc} alt={t('co.previewAlt')} />
                          ) : styleId && order && sketch ? (
                            <SketchView orderId={order.id} sketch={sketch} look={sketchLook} redrawing={redrawing} paper={paper} notices={false} />
                          ) : styleId && quick?.strokes.length ? (
                            <StyleStrokes data={quick} className="co-own-quick" />
                          ) : (
                            <span className="co-hint">{t('co.previewWait')}</span>
                          )}
                        </div>
                        {previewSrc && <PreviewPager page={previewPage} pages={previewPages} onPage={setPreviewPage} />}
                        {previewSrc && <span className="co-sub-hint">{t('co.place.sheet', { size: sheet })}</span>}
                        {previewSrc && previewProblem && <span className="co-sub-hint co-preview-stale" role="status">{t('co.place.lastGood')}</span>}
                        <PaperPhoto paper={paper} />

                        <label className="co-cell">
                          {t('co.fontSize')}
                          <input
                            inputMode="decimal"
                            placeholder={t('co.fontSizePh')}
                            value={fontSize}
                            onChange={(e) => setFontSize(e.target.value.replace(/[^\d.]/g, '').slice(0, 5))}
                          />
                        </label>
                      </section>
                    </>
                  )}

                  {mode === 'upload' && (
                    <>
                      <div className="co-mode">
                        <h3 className="co-restore-title" id="co-mode-h">{t('co.mode.title')}</h3>
                        <div className="co-tray co-tray--2 co-pick" role="radiogroup" aria-labelledby="co-mode-h" title={photoLock ?? undefined}>
                          {[false, true].map((on) => (
                            <button key={String(on)} type="button" role="radio" aria-checked={assisted === on} disabled={!!photoLock} className={`co-opt${assisted === on ? ' on' : ''}`} onClick={() => pickRestoration(on)}>
                              <span className="co-pick-text">
                                <span className="co-opt-name">{t(on ? 'co.mode.assisted' : 'co.mode.faithful')}</span>
                                <span className="co-opt-sub">{t(on ? 'co.mode.assistedSub' : 'co.mode.faithfulSub')}</span>
                              </span>
                              <span className="co-pick-radio" aria-hidden="true" />
                            </button>
                          ))}
                        </div>
                      </div>
                      {aiPhotoInfo?.available && (
                        // One row to press (owner 2026-12-20): the box, its name and a "Recommended" tag, and under them, always
                        // in full, the backend's sentence that says who gets the photo (it is what the customer agrees to).
                        <label className={`co-ai-consent${aiPhotoOk ? ' is-on' : ''}${photoLock ? ' is-locked' : ''}`} title={photoLock ?? undefined}>
                          <input type="checkbox" checked={aiPhotoOk} disabled={!!photoLock} onChange={(e) => tickAiPhoto(e.target.checked)} aria-describedby="co-ai-consent-text" />
                          <span className="co-ai-consent-body">
                            <span className="co-ai-consent-row">
                              <span className="co-ai-consent-title">{t('co.ai.consent')}</span>
                              <span className="co-ai-consent-tag">{t('co.ai.recommended')}</span>
                            </span>
                            <span className="co-ai-consent-text" id="co-ai-consent-text">{photoConsentText(t, lang, aiPhotoInfo)}</span>
                          </span>
                        </label>
                      )}
                      <label
                        className={`co-drop${photoLock ? ' is-locked' : ''}`}
                        title={photoLock ?? undefined}
                        aria-busy={!!photoLock}
                        onDragOver={(e) => e.preventDefault()}
                        onDrop={(e) => {
                          e.preventDefault()
                          if (!photoLock) void addFiles(e.dataTransfer.files)
                        }}
                      >
                        <input type="file" multiple accept={UPLOAD_PICKER_ACCEPT} className="co-file" disabled={!!photoLock} onChange={(e) => { void addFiles(e.target.files); e.target.value = '' }} />
                        <span className="co-drop-icon">
                          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                            <path d="m17 8-5-5-5 5" />
                            <path d="M12 3v12" />
                          </svg>
                        </span>
                        <span className="co-drop-title">{t('co.dropPhoto')}</span>
                        <span className="co-meta">{t('co.dropMeta', { mb: MAX_UPLOAD_MB })}</span>
                      </label>
                      {uploading > 0 && <p className="co-hint" role="status">{t(aiPhotoOn ? 'co.ai.checking' : 'co.uploading')}</p>}
                      {aiOn && <p className="co-hint">{t('oa.photoHint')}</p>}
                      {order && photos.map((p, i) => (
                        <PhotoRow
                          key={p.id}
                          orderId={order.id}
                          input={p}
                          index={i + 1}
                          busy={busy}
                          locked={photoLock}
                          onEdit={(change) => changePhoto(p.id, change)}
                          onRemove={() => removeInput(p.id)}
                        />
                      ))}
                      {order && photos.length > 0 && !aiOn && (working || sketch) && (
                        <RestoreHow how={sketch?.restored ?? []} working={working} ai={aiInRestore} />
                      )}
                      {/* With the assistant the restoration is its work: it shows in the sketch box below, where parts of it can be picked. */}
                      {order && photos.length > 0 && !aiOn && (
                        <section className="co-restore" aria-labelledby="co-restore-h" aria-busy={working}>
                          <div className="co-restore-head">
                            <div className="co-restore-copy">
                              <h3 id="co-restore-h" className="co-restore-title">{t('co.restore.title')}</h3>
                              <p className="co-hint">{t(sketch ? 'co.restore.ready' : 'co.restore.intro')}</p>
                            </div>
                            <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={!canRestore} onClick={() => void restore()}>
                              {t(redrawOnly ? 'co.restore.updating' : working ? 'co.restore.working' : sketch ? 'co.restore.again' : 'co.restore.run')}
                            </button>
                          </div>
                          {hasPdf && <p className="co-hint">{t('co.restore.pdf')}</p>}
                          {photoBlocked && <p className="co-hint">{t('co.restore.blocked')}</p>}
                          {working && <RestoreProgress redraw={redrawOnly} />}
                          {sketch && (
                            <div className="co-restore-stage">
                              <SketchView orderId={order.id} sketch={sketch} look={sketchLook} redrawing={redrawing} paper={paper} outdatedKey="co.restore.stale" />
                              {restoreStale && !restoring && !redrawing && <span className="oa-stale" role="status">{t('co.restore.stale')}</span>}
                            </div>
                          )}
                          {sketch && customerNotes(sketch.warnings).length > 0 && (
                            <div className="co-restore-notes">
                              <b>{t('co.restore.notes')}</b>
                              <ul>{customerNotes(sketch.warnings).map((w, i) => <li key={i}>{sketchNote(t, w)}</li>)}</ul>
                            </div>
                          )}
                        </section>
                      )}
                    </>
                  )}

                  {mode === 'draw' && (
                    <div className="co-sheet">
                      <div className="co-sheet-thumb">
                        {order && canvas?.canvas ? <OrderPreview order={{ ...order, inputs: [canvas] }} inkColor={ink?.hex} paperTone={paper?.toneHex} paperFace={paper?.faceUrl} penMm={pen?.strokeWidthMm} /> : <span className="vh-mono">{t('co.blank')}</span>}
                      </div>
                      <div className="co-sheet-text">
                        <span className="co-sheet-title">{t(strokes > 0 ? 'co.drawReady' : 'co.drawNone')}</span>
                        <span className="co-meta">{t(strokes === 1 ? 'co.stroke' : 'co.strokes', { n: strokes })}</span>
                        <button className="co-btn co-btn--solid co-btn--sm" disabled={busy} onClick={() => void openCanvas()}>
                          {t(strokes > 0 ? 'co.editCanvas' : 'co.openCanvas')}
                        </button>
                      </div>
                    </div>
                  )}
                </>
              )}

              {step === 1 && (
                <>
                  <div className="co-intro">
                    {backTo}
                    <h2 className="co-h2">{t('co.s2.title')}</h2>
                    <p className="co-lede">{t('co.s2.lede')}</p>
                  </div>

                  <div className="co-tray co-tray--2 co-pick" role="radiogroup" aria-label={t('co.who')}>
                    <button type="button" role="radio" aria-checked={!suggest} className={`co-opt${!suggest ? ' on' : ''}`} onClick={() => suggest && toggleSuggest(false)}>
                      <span className="co-pick-icon" aria-hidden="true"><User weight="duotone" /></span>
                      <span className="co-pick-text">
                        <span className="co-opt-name">{t('co.who.self')}</span>
                        <span className="co-opt-sub">{t('co.who.selfSub')}</span>
                      </span>
                      <span className="co-pick-radio" aria-hidden="true" />
                    </button>
                    <button type="button" role="radio" aria-checked={suggest} className={`co-opt${suggest ? ' on' : ''}`} onClick={() => !suggest && toggleSuggest(true)}>
                      <span className="co-pick-icon" aria-hidden="true"><Storefront weight="duotone" /></span>
                      <span className="co-pick-text">
                        <span className="co-opt-name">{t('co.suggest')}</span>
                        <span className="co-opt-sub">{t('co.suggestSub')}</span>
                      </span>
                      <span className="co-pick-radio" aria-hidden="true" />
                    </button>
                  </div>
                  {suggest && (
                    <p className="co-note" role="status">
                      {!leftToWorkshop ? t('co.suggest.none') : t(picked ? 'co.suggest.left' : 'co.suggest.all', { items: leftToWorkshop })}
                    </p>
                  )}

                  {notice && <p className="co-notice" role="status">{t(notice)}</p>}

                  <div className="co-chain-row">
                  <ol className="co-chain" aria-label={t('co.chain')}>
                    <li className={paper ? 'done' : 'now'}><b>1</b> {t('co.paper')}: <span>{paper ? <><PaperThumb photo={paper.imageUrl} small /> {tn(paper.name)}</> : t(suggest ? 'co.chain.workshop' : 'co.sum.notChosen')}</span></li>
                    <li className={pen ? 'done' : paper ? 'now' : ''}><b>2</b> {t('co.pen')}: <span>{pen ? tn(pen.name) : t(suggest ? 'co.chain.workshop' : 'co.sum.notChosen')}</span></li>
                    <li className={ink ? 'done' : pen ? 'now' : ''}>
                      <b>3</b> {t('co.ink')}:{' '}
                      <span>{ink ? <><i className="co-ink-dot co-ink-dot--sm" style={{ background: ink.hex ?? 'var(--t5)' }} /> {tn(ink.name)}</> : t(suggest ? 'co.chain.workshop' : 'co.sum.notChosen')}</span>
                    </li>
                  </ol>
                  {(!!paperId || !!penId || !!inkId) && (
                    <button type="button" className="co-clear" onClick={clearMaterials}>{t('co.clear')}</button>
                  )}
                  </div>

                  <div className="co-group">
                    <span className="co-group-label">1. {t('co.paper')}</span>
                    <div className="co-chips" role="group" aria-label={t('co.sizeFilter')}>
                      {['', ...new Set((papers.data ?? []).map((p) => p.size))].map((sz) => (
                        <button key={sz || 'all'} className={`co-chip${sizeFilter === sz ? ' on' : ''}`} onClick={() => setSizeFilter(sz)}>
                          {sz || t('co.sizeAll')}
                        </button>
                      ))}
                    </div>
                    <PaperShelf papers={(papers.data ?? []).filter((o) => !sizeFilter || o.size === sizeFilter)} paperId={paperId} onPick={pickPaper} />
                    {papers.loading && <span className="co-hint">{t('co.loading')}</span>}
                    {!!papers.error && <span className="co-hint">{errText(t, orderErrorKey(papers.error))}</span>}
                  </div>

                  <div className="co-group">
                    <span className="co-group-label">2. {t('co.pen')}</span>
                    {!paperId && <span className="co-hint">{t(suggest ? 'co.skipHint' : 'co.pickPaperFirst')}</span>}
                    {!!paperId && <PenShelf pens={pens.data ?? []} penId={penId} onPick={pickPen} />}
                    {!!paperId && !pens.loading && !pens.data?.length && <span className="co-hint">{t('co.noPens')}</span>}
                  </div>

                  <div className="co-group">
                    <span className="co-group-label">3. {t('co.ink')}</span>
                    {!penId && <span className="co-hint">{t(suggest ? 'co.skipHint' : 'co.pickPenFirst')}</span>}
                    {!!penId && <InkShelf inks={inks.data ?? []} inkId={inkId} onPick={pickInk} />}
                    {!!penId && inks.loading && <span className="co-hint">{t('co.loading')}</span>}
                    {!!penId && !inks.loading && !inks.data?.length && <span className="co-hint">{t('co.noInks')}</span>}
                  </div>

                  <div className="co-qty">
                    <div className="co-qty-text">
                      <span className="co-qty-title">{t('co.qty')}</span>
                      <span className="co-qty-sub">{t('co.qtyHint')}</span>
                    </div>
                    <div className="co-stepper">
                      <button aria-label={t('co.dec')} onClick={() => clampQty(qty - 1)}>−</button>
                      <input type="number" aria-label={t('co.qty')} min={1} max={MAX_QTY} value={qty} onChange={(e) => clampQty(+e.target.value)} />
                      <button aria-label={t('co.inc')} onClick={() => clampQty(qty + 1)}>+</button>
                    </div>
                  </div>

                  <div className="co-field">
                    <label className="co-group-label" htmlFor="co-note">{t('co.noteLabel')}</label>
                    <textarea
                      id="co-note"
                      className="co-text"
                      rows={3}
                      maxLength={2000}
                      value={note}
                      placeholder={t('co.notePh')}
                      onChange={(e) => setNote(e.target.value)}
                    />
                  </div>
                </>
              )}

              {step === 2 && (
                <>
                  <div className="co-intro">
                    {backTo}
                    <h2 className="co-h2">{t('co.s3.title')}</h2>
                    <p className="co-lede">{t('co.s3.lede')}</p>
                  </div>
                  <div className="co-sum">
                    {summary.map((r) => (
                      <div key={r.k} className="co-sum-row">
                        <span className="co-sum-k">{r.k}</span>
                        <span className="co-sum-v">{r.v}</span>
                        <button className="vh-link" onClick={() => goTo(r.to)}>{t('co.edit')}</button>
                      </div>
                    ))}
                    <div className="co-sum-row">
                      <span className="co-sum-k">{t('co.sum.estimate')}</span>
                      <span className="co-sum-v">{range}</span>
                    </div>
                  </div>
                  {!!order?.warnings.length && (
                    <div className="co-callout" role="status">
                      <b>{t('co.warnings')}</b>
                      {order.warnings.map((w) => <span key={w}>{t(`warn.${w}`)}</span>)}
                    </div>
                  )}
                </>
              )}
              </fieldset>
            </div>

            {aiOn && (
              <section className="co-sketch" aria-labelledby="co-sketch-t">
                <div className="co-sketch-head">
                  <div>
                    <h3 id="co-sketch-t" className="co-h3">{t('oa.sketchTitle')}</h3>
                    {/* What the picture is drawn in, so a paper or ink the assistant picked is seen to be on the order. */}
                    {(paper || ink) && (
                      <p className="co-sketch-mat" aria-live="polite">
                        {paper && <span>{t('co.paper')}: <b>{tn(paper.name)}</b></span>}
                        {ink && (
                          <span>
                            {t('co.ink')}: <i className="co-ink-dot co-ink-dot--sm" style={{ background: ink.hex ?? 'var(--t5)' }} aria-hidden="true" /> <b>{tn(ink.name)}</b>
                          </span>
                        )}
                      </p>
                    )}
                  </div>
                  <details className="oa-est">
                    <summary>
                      <span>{t('co.range')}</span>
                      <b className="oa-est-total">{range}</b>
                    </summary>
                    <dl className="oa-est-lines">
                      <div><dt>{t('co.sum.materials')}</dt><dd>{materialsLabel}</dd></div>
                      <div><dt>{t('co.sum.qty')}</dt><dd>{qty}</dd></div>
                    </dl>
                    <span className="oa-fine">{t(est && !est.materialsPriced ? 'co.pickMaterialsHint' : 'co.fine')}</span>
                  </details>
                </div>
                <div className={`co-sketch-stage${aiBusy ? ' busy' : ''}`} aria-busy={aiBusy}>
                  {order && sketch ? (
                    <SketchView orderId={order.id} sketch={sketch} look={sketchLook} redrawing={redrawing} paper={paper} selection={selection} onSelection={setSelection} pickLocked={aiBusy || step === 2}
                      photos={mode === 'upload' ? photos : undefined} />
                  ) : mode === 'text' && previewSrc ? (
                    // No sketch yet: the words are drawn by the backend on the chosen paper, in the chosen pen and ink, so a
                    // paper or ink picked in step 2 shows here at once, as it does in the manual preview.
                    <div className="oa-view">
                      <img className="oa-view-img" src={previewSrc} alt={t('co.previewAlt')} />
                      <PreviewPager page={previewPage} pages={previewPages} onPage={setPreviewPage} />
                      <PaperPhoto paper={paper} />
                    </div>
                  ) : mode === 'text' && styleId && quick?.strokes.length ? (
                    <StyleStrokes data={quick} className="co-own-quick" />
                  ) : (
                    <span className="co-hint">{t(mode === 'upload' ? 'oa.sketchEmptyPhoto' : 'oa.sketchEmpty')}</span>
                  )}
                </div>
              </section>
            )}

            {err && <p className="lg-error" role="alert">{errText(t, err)}</p>}

            <div className="co-nav">
              <button className="co-btn co-btn--line co-back" disabled={step === 0 || aiBusy || !!stepLock} title={stepLock ?? undefined} onClick={() => step > 0 && goTo(step - 1)}>
                {t('co.back')}
              </button>
              <div className="co-next-wrap">
                <span className={`co-need${ok ? ' ok' : ''}`} role="status">
                  <i aria-hidden="true" />
                  {ok ? (step < 2 ? t(`co.ready.${step}`) : saveLabel) : <><b>{t('co.needLabel')}:</b> {hints[step]}</>}
                </span>
                <button className="co-btn co-btn--solid co-next" disabled={!ok} onClick={next}>
                  {step === 2 ? t(rewrite ? 'co.resubmit' : busy ? 'co.sending' : 'co.submit') : t('co.continue')}
                </button>
              </div>
            </div>
          </div>

          <div className={`co-side${aiOn ? ' co-side--ai' : ''}`}>
            {aiOn ? (
              <OrderAssistant
                orderId={orderId}
                ensureOrder={ensureOrderId}
                sketch={sketch}
                photoMode={mode === 'upload'}
                photoCount={photos.length}
                photoWarnings={photos.map((p, i) => ({ n: i + 1, issues: photoBlocking(p).length ? [] : photoIssues(p) })).filter((w) => w.issues.length > 0)}
                photoBlocks={blockedPhotos}
                uploading={uploading > 0}
                onAttach={attachForAi}
                selection={selection}
                onClearSelection={() => setSelection(emptySelection())}
                onChanged={aiChanged}
                onBusy={setAiBusy}
                onConsentNeeded={consentNeeded}
                picked={{ paperId, penId, inkId, templateId }}
                onPickMaterial={pickFromChat}
                onPickTemplate={mode === 'text' ? setTemplateId : undefined}
                cardText={dText || t('co.fontSample')}
                brokenTemplates={broken}
                onBrokenTemplate={(id) => setBroken((b) => (b.includes(id) ? b : [...b, id]))}
                locked={step === 2}
              />
            ) : (
              <aside className="co-rail" aria-labelledby="co-preview-title" style={paper?.toneHex ? { ['--sheet-tone' as string]: paper.toneHex } : undefined}>
                <h2 id="co-preview-title" className="co-h3 co-preview-title">{t('oa.sketchTitle')}</h2>
                <div className="co-preview">
                  {/* Upload mode, step 1: the restoration sits under the photos and this box keeps the original for comparison.
                      From the materials step on it shows the restoration in the chosen paper, pen and ink, as the text mode does. */}
                  {order && sketch && (mode !== 'upload' || step > 0) ? (
                    <SketchView orderId={order.id} sketch={sketch} look={sketchLook} redrawing={redrawing} closeUp ink={ink?.hex} photos={mode === 'upload' ? photos : undefined}
                      notices={false} />
                  ) : mode === 'text' && previewSrc ? (
                    <img className="co-preview-img" src={previewSrc} alt={t('co.previewAlt')} />
                  ) : mode === 'text' && styleId ? (
                    quick?.strokes.length ? <StyleStrokes data={quick} className="co-own-quick" /> : <span className="co-hint">{t('co.src.railEmpty')}</span>
                  ) : order && order.inputs.length ? (
                    <OrderPreview order={order} inkColor={ink?.hex} paperTone={paper?.toneHex} paperFace={paper?.faceUrl} penMm={pen?.strokeWidthMm} />
                  ) : (
                    <span className="co-hint">{t('co.previewEmpty')}</span>
                  )}
                </div>
                {/* What is said about the sketch sits under the box, never over the picture. */}
                {order && sketch && (mode !== 'upload' || step > 0) && (redrawing ? (
                  // upload mode has the progress bar of the restoration just below instead
                  mode === 'upload' ? null : <span className="co-hint co-rail-note" role="status" aria-busy="true">{t('oa.redrawing')}</span>
                ) : sketch.inputsChanged || (mode === 'upload' && restoreStale) ? (
                  <span className="oa-stale oa-stale--flow co-rail-note" role="status">{t(mode === 'upload' ? 'co.restore.stale' : 'oa.outdated')}</span>
                ) : null)}
                {mode === 'text' && styleId && !(order && sketch) && quick?.strokes.length ? (
                  <span className="co-hint co-rail-note" role="status" aria-busy={restoring}>{t(restoring ? 'co.src.drawing' : 'co.src.quickNote')}</span>
                ) : null}
                {/* Words that take more than one sheet: the box shows one sheet, these turn to the others. */}
                {!(order && sketch) && mode === 'text' && previewSrc && (
                  <PreviewPager page={previewPage} pages={previewPages} onPage={setPreviewPage} className="co-rail-note co-rail-pager" />
                )}
                {/* The styled preview, cut to its writing: in the small box the pen's line and the ink do not show. */}
                {!(order && sketch && mode !== 'upload') && mode === 'text' && <CloseUp src={previewSrc} ink={ink?.hex} />}
                {mode === 'upload' && step > 0 && order && photos.length > 0 && (
                  <div className="co-rail-restore" aria-busy={restoring}>
                    {!sketch && <p className="co-hint">{t(photoBlocked ? 'co.restore.blocked' : hasPdf ? 'co.restore.pdf' : 'co.restore.intro')}</p>}
                    {working && <RestoreProgress redraw={redrawOnly} />}
                    {!redrawOnly && (!sketch || restoreStale || sketch.inputsChanged) && (
                      <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={!canRestore} onClick={() => void restore()}>
                        {t(working ? 'co.restore.working' : sketch ? 'co.restore.again' : 'co.restore.run')}
                      </button>
                    )}
                  </div>
                )}
                {/* On Materials the customer sees the words on the chosen paper: letter height, style and layout change here too. Not on
                    Review: there a change starts with Edit on its line (it opens that step). */}
                {mode === 'text' && !styleId && step === 1 && !!templates.data?.length && (
                  <QuickTextStyle
                    fontSize={fontSize}
                    onFontSize={setFontSize}
                    templates={templates.data}
                    templateId={templateId}
                    onTemplate={setTemplateId}
                    text={dText || t('co.fontSample')}
                    broken={broken}
                    onBroken={(id) => setBroken((b) => (b.includes(id) ? b : [...b, id]))}
                    alignment={alignment}
                    onAlignment={setAlignment}
                    place={place}
                    onPlace={setPlace}
                    sheet={sheet}
                    preview={previewSrc}
                    disabled={busy}
                  />
                )}
                <PaperPhoto paper={paper} />
                <EstimateTicket
                  paper={paper ? { name: tn(paper.name), swatch: paper.toneHex } : null}
                  pen={pen ? { name: tn(pen.name) } : null}
                  ink={ink ? { name: tn(ink.name), swatch: ink.hex } : null}
                  fallback={materialsLabel}
                  qty={qty}
                  chars={charsLabel}
                  priceMin={est?.priceMin ?? null}
                  priceMax={est?.priceMax ?? null}
                  notes={[
                    est ? t(`co.basis.${est.basis}`) : '',
                    est && !est.materialsPriced ? t('co.pickMaterialsHint') : '',
                    t('co.fine'),
                  ].filter(Boolean)}
                />
              </aside>
            )}
            <Link to="/account/drafts" className="co-btn co-btn--line co-save">{t('co.saveExit')}</Link>
          </div>
        </div>
      </div>
    </Frame>
  )
}
