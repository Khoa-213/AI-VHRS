import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from 'react'
import { X } from '@phosphor-icons/react'
import CustomerFrame from '../../components/layout/CustomerFrame'
import { useT } from '../../i18n'
import { Link, navigate } from '../../router/router'
import { errText, orderErrorKey } from '../../services/orders'
import {
  confirmSlip, getDrawnPage, getSheetLayout, getStyle, getStyleCells, putDrawnPage, reviseStyle, sheetPdfUrl, submitStyle, toBoxMm, uploadSheetPage,
  previewStyle, type CellStatus, type SheetCell, type SheetLayout, type Stroke, type Style,
} from '../../services/styles'
import StylePreview from '../../components/handwriting/StylePreview'
import StyleGuide from './StyleGuide'
import './styles.css'

type Strokes = Record<string, Stroke[]>            // cell id -> strokes (mm from the box's top-left)
const PEN_MM = 0.5

/** The box as a small picture: the printed border, the baseline and x-height ticks, and the strokes drawn in it. */
function BoxSvg({ lay, strokes }: { lay: SheetLayout; strokes: Stroke[] }) {
  const b = lay.boxMm
  const base = lay.baselineMm
  const xh = base - lay.xHeightMm
  return (
    <svg viewBox={`-1.5 -1 ${b + 3} ${b + 2}`} aria-hidden>
      <rect x={0} y={0} width={b} height={b} fill="none" stroke="#bbb" strokeWidth={0.25} />
      {[base, xh].map((y) => <path key={y} d={`M-1.5 ${y}H0 M${b} ${y}h1.5`} stroke="#333" strokeWidth={0.3} />)}
      {strokes.map((s, i) => (
        <polyline key={i} points={s.map((p) => `${p[0]},${p[1]}`).join(' ')} fill="none" stroke="#1b2440" strokeWidth={PEN_MM}
          strokeLinecap="round" strokeLinejoin="round" />
      ))}
    </svg>
  )
}

/**
 * One box, large, to write in with a pen (iPad + Apple Pencil), a finger or the mouse. Points are kept in millimetres of
 * the box, so what is sent is what the printed sheet would hold. Every move redraws the whole box: a box has few strokes.
 */
/** After a box came back flagged this many times (written, then written again twice) the customer may confirm it. */
const SLIP_TRIES = 3

/** A box just written that looks like the letter next to it on the sheet (the backend's `suspects`). */
interface Slip { cell: string; char: string; like: string; tries: number }

function Pad({ lay, cell, strokes, onChange, onPrev, onNext, onClose, slip, onRewrite, onConfirm, checking }: {
  lay: SheetLayout; cell: SheetCell; strokes: Stroke[]; onChange: (s: Stroke[]) => void
  onPrev: (() => void) | null; onNext: (() => void) | null; onClose: () => void
  slip: Slip | null; onRewrite: (cell: string) => void; onConfirm: (cell: string) => void; checking: boolean
}) {
  const t = useT()
  const ref = useRef<HTMLDialogElement>(null)
  const cv = useRef<HTMLCanvasElement>(null)
  const cur = useRef<Stroke | null>(null)
  // a warning that arrives while the pen is down waits for the stroke to end, so the pad never moves under the pen
  const [penDown, setPenDown] = useState(false)
  const [shown, setShown] = useState<Slip | null>(null)
  useEffect(() => { if (!penDown) setShown(slip) }, [slip, penDown])
  const canConfirm = !!shown && shown.tries >= SLIP_TRIES
  const size = Math.min(380, Math.max(240, (typeof window === 'undefined' ? 380 : window.innerWidth) - 72))
  const dpr = typeof window === 'undefined' ? 1 : Math.min(2, window.devicePixelRatio || 1)

  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])

  const paint = useCallback((live: Stroke | null) => {
    const c = cv.current
    if (!c) return
    const ctx = c.getContext('2d')!
    const k = (size * dpr) / lay.boxMm
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, c.width, c.height)
    ctx.setTransform(k, 0, 0, k, 0, 0)
    ctx.lineWidth = 0.08
    ctx.strokeStyle = '#555'
    for (const y of [lay.baselineMm, lay.baselineMm - lay.xHeightMm]) {
      ctx.setLineDash([0.4, 0.4])
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(lay.boxMm, y); ctx.stroke()
    }
    ctx.setLineDash([])
    ctx.lineCap = ctx.lineJoin = 'round'
    ctx.strokeStyle = '#1b2440'
    ctx.lineWidth = PEN_MM
    for (const s of [...strokes, ...(live ? [live] : [])]) {
      ctx.beginPath()
      s.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])))
      if (s.length === 1) ctx.lineTo(s[0][0] + 0.01, s[0][1])
      ctx.stroke()
    }
  }, [strokes, size, dpr, lay])
  useEffect(() => paint(null), [paint])

  const mm = (e: RPointerEvent<HTMLCanvasElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect()
    const f = lay.boxMm / r.width
    const clamp = (v: number) => Math.min(lay.boxMm, Math.max(0, v))
    return [Math.round(clamp((e.clientX - r.left) * f) * 100) / 100, Math.round(clamp((e.clientY - r.top) * f) * 100) / 100]
  }
  const down = (e: RPointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0 && e.pointerType === 'mouse') return
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* not every device */ }
    cur.current = [mm(e)]
    setPenDown(true)
    paint(cur.current)
  }
  const move = (e: RPointerEvent<HTMLCanvasElement>) => {
    if (!cur.current) return
    const p = mm(e)
    const last = cur.current[cur.current.length - 1]
    if (Math.hypot(p[0] - last[0], p[1] - last[1]) < 0.12) return
    cur.current.push(p)
    paint(cur.current)
  }
  const up = () => {
    if (!cur.current) return
    const s = cur.current
    cur.current = null
    setPenDown(false)
    onChange([...strokes, s])
  }

  return (
    <dialog ref={ref} className="hw-pad" onClose={onClose} aria-label={t('hs.w.pad.title', { char: cell.char })}>
      <div className="hw-pad-in">
        <div className="hw-pad-head">
          <span className="hw-pad-char">{cell.char}</span>
          <span className="hw-pad-hint">{checking ? <em className="hw-pad-checking" role="status">{t('hs.w.pad.checking')}</em> : t('hs.w.pad.hint')}</span>
          <button type="button" className="hw-pad-x" aria-label={t('hs.w.pad.close')} title={t('hs.w.pad.close')} onClick={() => ref.current?.close()}>
            <X size={18} weight="bold" aria-hidden />
          </button>
        </div>
        {shown && (
          <div className="hw-pad-slip" role="alert">
            <div>
              <b>{t('hs.w.pad.slip', { char: shown.char, like: shown.like })}</b>
              <span>{t('hs.w.pad.slipWhy', { like: shown.like })}</span>
              {canConfirm && <span>{t('hs.w.pad.confirmHint', { char: shown.char })}</span>}
            </div>
            <div className="hw-pad-slip-act">
              {shown.cell !== cell.id && (
                <button type="button" className="co-btn co-btn--solid co-btn--sm" onClick={() => onRewrite(shown.cell)}>{t('hs.w.pad.rewrite', { char: shown.char })}</button>
              )}
              {canConfirm && (
                <button type="button" className="co-btn co-btn--line co-btn--sm" onClick={() => onConfirm(shown.cell)}>{t('hs.w.pad.confirm')}</button>
              )}
            </div>
          </div>
        )}
        <canvas ref={cv} width={size * dpr} height={size * dpr} style={{ width: size, height: size }}
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
        <div className="hw-pad-row">
          <div>
            <button type="button" className="co-btn co-btn--ghost co-btn--sm" disabled={!strokes.length} onClick={() => onChange(strokes.slice(0, -1))}>{t('hs.w.pad.undo')}</button>
            <button type="button" className="co-btn co-btn--ghost co-btn--sm" disabled={!strokes.length} onClick={() => onChange([])}>{t('hs.w.pad.clear')}</button>
          </div>
          <div>
            <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={!onPrev} onClick={() => onPrev?.()}>{t('hs.w.pad.prev')}</button>
            {onNext
              ? <button type="button" className="co-btn co-btn--solid co-btn--sm" onClick={onNext}>{t('hs.w.pad.next')}</button>
              : <button type="button" className="co-btn co-btn--solid co-btn--sm" onClick={() => ref.current?.close()}>{t('hs.w.pad.done')}</button>}
          </div>
        </div>
      </div>
    </dialog>
  )
}

/**
 * The writer of one handwriting style: the three pages of the sample sheet as boxes to write in on the screen (tap a box,
 * write it large, go on to the next), saved page by page (`PUT .../drawn`), or photographed from the printed sheet
 * (`uploadSheetPage`); then sent to the Manager. The states of the boxes are the backend's reading, never a local guess.
 */
export default function StyleWriter({ id }: { id: number }) {
  const t = useT()
  const [style, setStyle] = useState<Style | null>(null)
  const [lay, setLay] = useState<SheetLayout | null>(null)
  const [page, setPage] = useState(1)
  const [drawn, setDrawn] = useState<Record<number, Strokes>>({})
  const [status, setStatus] = useState<Record<string, CellStatus>>({})
  /** What the server read in every box (a photo or the screen), in mm of the box: shown where the page has nothing drawn here. */
  const [read, setRead] = useState<Strokes>({})
  const [rejected, setRejected] = useState<Set<string>>(new Set())
  const [dirty, setDirty] = useState<Record<number, boolean>>({})
  /** Boxes of a page carried over unchanged from its photo (sent with `traced`), per page: written again, a box leaves it. */
  const [traced, setTraced] = useState<Record<number, Set<string>>>({})
  const [pad, setPad] = useState<string | null>(null)
  const [busy, setBusy] = useState<'save' | 'submit' | 'upload' | 'pdf' | null>(null)
  const [err, setErr] = useState('')
  const [loadErr, setLoadErr] = useState('')

  /** The server's reading of every box done so far: its state, its strokes and whether the Manager dropped it. */
  const loadRead = useCallback(async (l: SheetLayout, s?: Style) => {
    let cellsRead
    try {
      cellsRead = await getStyleCells(id)
    } catch {
      // A backend from before GET /styles/{id}/cells: the box states as before (flagged boxes from `issues`, every other
      // box of a done page read fine), without the strokes of photographed pages.
      const cur = s ?? (await getStyle(id))
      const st: Record<string, CellStatus> = {}
      for (const i of cur.issues) st[i.cell] = i.status
      for (const pg of cur.pages) for (const c of l.cells) if (c.page === pg.pageNo && !(c.id in st)) st[c.id] = 'OK'
      setStatus(st)
      return
    }
    setStatus(Object.fromEntries(cellsRead.map((c) => [c.cell, c.status])))
    setRead(Object.fromEntries(cellsRead.map((c) => [c.cell, toBoxMm(c.strokes, l)])))
    setRejected(new Set(cellsRead.filter((c) => c.rejected).map((c) => c.cell)))
  }, [id])

  const load = useCallback(async () => {
    const [s, l] = await Promise.all([getStyle(id), getSheetLayout()])
    setStyle(s)
    setLay(l)
    const pages = await Promise.all(Array.from({ length: l.pages }, (_, k) => getDrawnPage(id, k + 1).catch(() => null)))
    const all: Record<number, Strokes> = {}
    const tr: Record<number, Set<string>> = {}
    pages.forEach((p, k) => {
      if (!p) return
      all[k + 1] = Object.fromEntries(p.cells.map((c) => [c.cell, c.strokes]))
      tr[k + 1] = new Set(p.cells.filter((c) => c.traced).map((c) => c.cell))
    })
    setDrawn(all)
    setTraced(tr)
    await loadRead(l, s)
  }, [id, loadRead])
  useEffect(() => {
    load().catch((e) => setLoadErr(errText(t, orderErrorKey(e))))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load])

  const cells = useMemo(() => (lay ? lay.cells.filter((c) => c.page === page) : []), [lay, page])
  const editable = style?.status === 'DRAFT'
  // a page written on the screen shows what was drawn here; a photographed page shows what the server traced in the photo
  const strokesOf = (cid: string) => (drawn[page] ? drawn[page][cid] ?? [] : read[cid] ?? [])

  const setStrokes = (cid: string, s: Stroke[]) => {
    const fromPhoto = !drawn[page]
    setDrawn((d) => {
      // writing a box again on a photographed page: the other boxes keep what was read in the photo, so saving the page
      // sends them too (marked traced, the photo stays with the page) and nothing already read is lost
      const base = d[page] ?? Object.fromEntries(cells.map((c) => [c.id, read[c.id] ?? []]))
      return { ...d, [page]: { ...base, [cid]: s } }
    })
    setTraced((tr) => {
      const set = new Set(fromPhoto ? cells.filter((c) => read[c.id]?.length).map((c) => c.id) : tr[page] ?? [])
      set.delete(cid)
      return { ...tr, [page]: set }
    })
    setDirty((x) => ({ ...x, [page]: true }))
    ver.current[page] = (ver.current[page] ?? 0) + 1
    touched.current.add(cid)
  }

  // Saves go one after the other (never skipped while another is on its way): leaving a box saves the page in the
  // background, and a save that was refused because one was running lost the check of the box just written.
  const latest = useRef({ style, drawn, traced, dirty })
  latest.current = { style, drawn, traced, dirty }
  const ver = useRef<Record<number, number>>({})                  // bumped by every change of a page
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const [checking, setChecking] = useState(0)
  const lastFresh = useRef<Style | null>(null)                    // the style as the last save left it
  const putPage = (pg: number): Promise<Style | null> => {
    const run = queue.current.then(async () => {
      const L = latest.current
      if (!L.style) return null
      // already sent by a save queued before this one: its answer holds this box's check too
      if (!L.dirty[pg]) return lastFresh.current
      const v = ver.current[pg] ?? 0
      const body = Object.entries(L.drawn[pg] ?? {}).filter(([, s]) => s.length)
        .map(([cell, strokes]) => (L.traced[pg]?.has(cell) ? { cell, strokes, traced: true } : { cell, strokes }))
      const res = await putDrawnPage(L.style.id, pg, body, PEN_MM)
      setStatus((st) => ({ ...st, ...Object.fromEntries(res.cells.map((c) => [c.cell, c.status])) }))
      if ((ver.current[pg] ?? 0) === v) setDirty((x) => ({ ...x, [pg]: false }))
      const fresh = await getStyle(L.style.id)
      lastFresh.current = fresh
      setStyle(fresh)
      return fresh
    })
    queue.current = run.catch(() => undefined)
    return run
  }

  const save = async (pg = page): Promise<Style | null> => {
    if (!style || !dirty[pg]) return null
    setErr('')
    setBusy('save')
    try {
      const fresh = await putPage(pg)
      if (lay) await loadRead(lay)
      return fresh
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
      return null
    } finally {
      setBusy(null)
    }
  }

  // Leaving a box in the pad saves the page behind the customer's back, so a box written for the letter next to it is
  // said at once, in the pad, while they are still writing (not only after the pad is closed).
  const [slip, setSlip] = useState<Slip | null>(null)
  const touched = useRef<Set<string>>(new Set())                  // boxes written since their page was last checked
  const tries = useRef<Record<string, number>>({})                // how many times a box came back flagged after writing it
  const leaveBox = async (from: string) => {
    if (!touched.current.has(from)) return
    const pg = page
    const before = new Set((latest.current.style?.suspects ?? []).map((x) => x.cell))
    const mineNow = new Set(touched.current)
    setChecking((n) => n + 1)
    try {
      const fresh = await putPage(pg)
      if (!fresh) return
      for (const c of mineNow) touched.current.delete(c)
      // no "keep it": a box written for another letter has to be written again (owner 2026-12-05)
      const flagged = fresh.suspects.filter((x) => x.pageNo === pg && !x.confirmed)
      for (const x of flagged) if (mineNow.has(x.cell)) tries.current[x.cell] = (tries.current[x.cell] ?? 0) + 1
      const hit = flagged.find((x) => x.cell === from) ?? flagged.find((x) => mineNow.has(x.cell)) ?? flagged.find((x) => !before.has(x.cell))
      // the red block stays until its box is written right (no "keep it"), and goes once it is; after the box came back
      // flagged SLIP_TRIES times the customer may say it is written right (owner 2026-12-05, "cách 2")
      const now = (x: { cell: string; char: string; like: string }): Slip => ({ ...x, tries: tries.current[x.cell] ?? 1 })
      setSlip((cur) => {
        if (hit) return now(hit)
        const still = cur && flagged.find((x) => x.cell === cur.cell)
        return still ? now(still) : null
      })
      if (lay) void loadRead(lay)
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setChecking((n) => n - 1)
    }
  }
  const confirmBox = async (cell: string) => {
    if (!style) return
    try {
      setStyle(await confirmSlip(style.id, cell))
      setSlip(null)
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    }
  }
  const goTo = (from: string, to: string | null) => {
    setPad(to)
    void leaveBox(from)
  }

  const submit = async () => {
    if (!style || busy) return
    setErr('')
    setBusy('submit')
    try {
      setStyle(await submitStyle(style.id))
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(null)
    }
  }

  const upload = async (file: File | undefined) => {
    if (!style || !file || busy) return
    setErr('')
    setBusy('upload')
    try {
      const res = await uploadSheetPage(style.id, page, file)
      setStatus((st) => ({ ...st, ...Object.fromEntries(res.cells.map((c) => [c.cell, c.status])) }))
      setDrawn((d) => {
        const next = { ...d }
        delete next[page]                 // the page is the photo now: its boxes show what was read in it
        return next
      })
      setDirty((x) => ({ ...x, [page]: false }))
      setStyle(await getStyle(style.id))
      if (lay) await loadRead(lay)
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(null)
    }
  }

  /** A turned-down style reopens here; an approved one gives a draft copy, opened in its place. */
  const revise = async () => {
    if (!style || busy) return
    setErr('')
    setBusy('submit')
    try {
      const s = await reviseStyle(style.id)
      if (s.id === style.id) setStyle(s)
      else navigate(`/account/styles/${s.id}`)
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(null)
    }
  }

  const openPdf = async () => {
    setBusy('pdf')
    try {
      window.open(await sheetPdfUrl(), '_blank', 'noopener')
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(null)
    }
  }

  const switchPage = (n: number) => {
    void save(page)
    setPage(n)
  }

  const padIndex = pad ? cells.findIndex((c) => c.id === pad) : -1
  const padCell = padIndex >= 0 ? cells[padIndex] : null
  const pageDone = (n: number) => style?.pages.some((p) => p.pageNo === n) ?? false
  const allDone = !!style && !!lay && Array.from({ length: lay.pages }, (_, k) => k + 1).every(pageDone)
  const anyDirty = Object.values(dirty).some(Boolean)
  const written = cells.filter((c) => strokesOf(c.id).length || (status[c.id] && status[c.id] !== 'EMPTY')).length
  const photographed = pageDone(page) && !drawn[page]
  const missingWords = style?.missing.map((m) => (/^[a-z_]+$/.test(m) && m.length > 1 ? t(`hs.mark.${m}`) : m)) ?? []
  // a photographed page: the boxes the backend's reading of the photo did not accept (empty included), to write again
  // boxes that look written for the letter next to them (a slip along the sheet): said before the style is sent
  // a box the customer confirmed is the Manager's to look at: it no longer holds the customer back
  const slips = (style?.suspects ?? []).filter((x) => !x.confirmed)
  const slipOf = Object.fromEntries(slips.map((x) => [x.cell, x.like]))
  const confirmedCells = new Set((style?.suspects ?? []).filter((x) => x.confirmed).map((x) => x.cell))
  const pageSlips = slips.filter((x) => x.pageNo === page)
  const pageMissing = editable && photographed
    ? [...new Set(cells.filter((c) => status[c.id] && status[c.id] !== 'OK').map((c) => c.char))] : []

  return (
    <CustomerFrame label="Handwriting" className="ac-frame">
      <div className="hw">
        <div className="hw-top">
          <Link to="/account/styles" className="hw-back">← {t('hs.w.back')}</Link>
          {style && <h1 className="hw-h1">{style.name}</h1>}
          {style && (
            <div className="hw-status">
              <span>{t(`hs.st.${style.status}`)}</span>
              <span>{t('hs.coverage', { pct: Math.round(style.coveragePct) })}</span>
              {!!style.issues.length && <span>{t('hs.w.issues', { n: style.issues.length })}</span>}
            </div>
          )}
        </div>
        {loadErr && <p className="lg-error" role="alert">{loadErr}</p>}
        {style?.status === 'PENDING_REVIEW' && <p className="hw-note">{t('hs.w.pending')}</p>}
        {style?.status === 'APPROVED' && (
          <div className="hw-note hw-note--row">
            <span>{t('hs.w.approved')} {t('hs.w.reviseApproved')}</span>
            <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={!!busy} onClick={() => void revise()}>{t('hs.w.revise')}</button>
          </div>
        )}
        {style?.status === 'REJECTED' && (
          <div className="hw-note hw-note--warn hw-note--row">
            <span>{t('hs.w.rejected', { note: style.reviewNote ?? '' })}</span>
            <button type="button" className="co-btn co-btn--solid co-btn--sm" disabled={!!busy} onClick={() => void revise()}>{t('hs.w.revise')}</button>
          </div>
        )}
        {editable && !!style?.reviewNote && <p className="hw-note hw-note--warn">{t('hs.w.reopened', { note: style.reviewNote, n: style.rejectedSamples.length })}</p>}
        {editable && !!missingWords.length && allDone && <p className="hw-note hw-note--warn">{t('hs.w.missing', { list: missingWords.join(', ') })}</p>}
        {editable && <p className="hs-intro">{t('hs.w.how')}</p>}
        <StyleGuide />

        {lay && style && (
          <>
            <div className="hw-tabs" role="tablist">
              {Array.from({ length: lay.pages }, (_, k) => k + 1).map((n) => (
                <button key={n} type="button" role="tab" aria-selected={page === n} className={`hw-tab${page === n ? ' on' : ''}`} onClick={() => switchPage(n)}>
                  {t('hs.w.page', { n })}
                  <small>{pageDone(n) ? '✓' : ''}{dirty[n] ? '•' : ''}</small>
                </button>
              ))}
            </div>
            <div className="hw-bar">
              <span className="hw-bar-note">
                {t('hs.w.progress', { done: written, total: cells.length })}
                {dirty[page] ? ` · ${t('hs.w.unsaved')}` : ''}
              </span>
              {editable && (
                <button type="button" className="co-btn co-btn--line co-btn--sm" disabled={!dirty[page] || !!busy} onClick={() => void save()}>
                  {t(busy === 'save' ? 'hs.w.saving' : 'hs.w.save')}
                </button>
              )}
            </div>
            {photographed && <p className="hw-note">{t('hs.w.photographed')}</p>}
            {!!pageMissing.length && <p className="hw-note hw-note--warn">{t('hs.w.pageMissing', { n: page, list: pageMissing.join(' ') })}</p>}
            {!!pageSlips.length && (
              <div className="hw-slip" role="status">
                <b>{t(editable ? 'hs.w.slip' : 'hs.w.slipLocked', { list: pageSlips.map((x) => t('hs.w.slipItem', { char: x.char, like: x.like })).join(', ') })}</b>
                {editable && (
                  <div className="hw-slip-act">
                    {pageSlips.map((x) => (
                      <button key={x.cell} type="button" className="co-btn co-btn--solid co-btn--sm" onClick={() => { setSlip(null); setPad(x.cell) }}>
                        {t('hs.w.pad.rewrite', { char: x.char })}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            <div className="hw-grid">
              {cells.map((c) => {
                const s = strokesOf(c.id)
                const st = status[c.id]
                const bad = st && st !== 'OK' && st !== 'EMPTY'
                const out = rejected.has(c.id)
                const like = !out && st === 'OK' ? slipOf[c.id] : undefined
                const cls = out ? 'hw-box--out' : bad || like ? 'hw-box--bad' : st === 'OK' ? 'hw-box--ok' : s.length ? '' : 'hw-box--empty'
                const vouched = !out && st === 'OK' && confirmedCells.has(c.id)
                const note = out ? t('hs.cell.rejected') : like ? t('hs.cell.like', { like }) : vouched ? t('hs.cell.confirmed') : st ? t(`hs.cell.${st}`) : undefined
                return (
                  <button key={c.id} type="button" className={`hw-box ${cls}`} disabled={!editable} onClick={() => setPad(c.id)}
                    aria-label={`${c.char}${note ? `, ${note}` : ''}`} title={note}>
                    <span className="hw-box-char">{c.char}</span>
                    <BoxSvg lay={lay} strokes={s} />
                    {(bad || out || st === 'OK') && <i className="hw-box-mark" aria-hidden />}
                  </button>
                )
              })}
            </div>
            {editable && (
              <div className="hw-paper">
                <span>{t('hs.w.paper')}</span>
                <div className="hw-paper-row">
                  <button type="button" className="co-btn co-btn--ghost co-btn--sm" disabled={!!busy} onClick={() => void openPdf()}>{t('hs.w.pdf')}</button>
                  <label className="co-btn co-btn--ghost co-btn--sm">
                    {t(busy === 'upload' ? 'hs.w.uploading' : 'hs.w.upload', { n: page })}
                    <input type="file" accept="image/jpeg,image/png" className="hw-file" disabled={!!busy} onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = '' }} />
                  </label>
                </div>
              </div>
            )}
            {!!style.pages.length && (
              <section className="hw-try">
                <h2>{t('hs.pv.title')}</h2>
                <p>{t('hs.pv.lede')}</p>
                <StylePreview load={(text) => previewStyle(style.id, text)} />
              </section>
            )}
            {err && <p className="lg-error" role="alert">{err}</p>}
            {editable && (
              <div className="hw-bar">
                <span className="hw-bar-note">{!allDone ? t('hs.w.submitHint') : slips.length ? t('hs.w.slipBlock', { n: slips.length }) : ''}</span>
                <button type="button" className="co-btn co-btn--solid" disabled={!allDone || anyDirty || !!busy || !!slips.length} onClick={() => void submit()}>
                  {t('hs.w.submit')}
                </button>
              </div>
            )}
          </>
        )}

        {padCell && lay && (
          <Pad
            key={padCell.id}
            lay={lay}
            cell={padCell}
            strokes={strokesOf(padCell.id)}
            onChange={(s) => setStrokes(padCell.id, s)}
            onPrev={padIndex > 0 ? () => goTo(padCell.id, cells[padIndex - 1].id) : null}
            onNext={padIndex < cells.length - 1 ? () => goTo(padCell.id, cells[padIndex + 1].id) : null}
            onClose={() => { if (pad === padCell.id) goTo(padCell.id, null) }}
            slip={slip && slip.cell !== padCell.id ? slip : null}
            onRewrite={(c) => { setSlip(null); setPad(c) }}
            onConfirm={(c) => void confirmBox(c)}
            checking={checking > 0}
          />
        )}
      </div>
    </CustomerFrame>
  )
}
