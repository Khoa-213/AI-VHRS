import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  ArrowClockwise, ArrowCounterClockwise, DotsSixVertical, Eraser, FrameCorners, Hand, MagnifyingGlassMinus, MagnifyingGlassPlus,
  PencilSimple, Plus, Toolbox, Trash, X,
} from '@phosphor-icons/react'
import { useT } from '../../i18n'
import type { Paper } from '../../services/orders'
import { HIT_MM, MAX_PAGES, MIN_STEP_MM, PEN_MM, SIZES, paperMm, blankPage, type EditorPage, type PaperSize } from './sketchPages'

// A call signature, not an arrow type: scripts/check-i18n.mjs reads an arrow followed by a generic as JSX text.
interface LoadBackdrop { (size: PaperSize): Promise<(string | null)[]> }

type Tool = 'pen' | 'erase' | 'pan'
type Pt = [number, number]

const path = (pts: Pt[]) => pts.map(([x, y]) => `${x},${y}`).join(' ')

const ZOOM_MIN = 0.5
const ZOOM_MAX = 6
const ZOOM_STEP = 1.25
const clampZoom = (z: number) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, z))
/** Room left around the page inside the drawing area, in pixels. */
const PAD = 48

/**
 * Draw or edit the pen path of a sketch. Opens over the whole screen like a paint program: a compact toolbar at
 * the top, pages on the side, the page as large as the screen allows, and a small tool dock floating over the page so
 * the tools stay at hand when zoomed in. Ctrl + wheel, a pinch or Ctrl +/- zoom at the pointer; the hand tool, the
 * middle button or Space + drag move the page.
 * The paper is an SVG whose units are millimetres, so what is drawn is exactly what is saved.
 * Pen strokes are saved as `manual`; strokes that came from a version keep their kind.
 */
export default function SketchEditor({ initial, tracked = false, backdrop, paper, busy, onSave, onCancel }: {
  initial: EditorPage[]
  /** The strokes carry their ids in the version: only removing them keeps the version's restoration regions. */
  tracked?: boolean
  /** OT-1: the customer's photos placed on a page of that size (photo n -> page n), drawn under the strokes to trace. */
  backdrop?: LoadBackdrop
  /** The paper the customer chose: its sheet picture (`faceUrl`) or colour (`toneHex`) is the page, as in the sketch pictures. */
  paper?: Pick<Paper, 'name' | 'faceUrl' | 'toneHex'> | null
  busy: boolean
  onSave: (pages: EditorPage[]) => void
  onCancel: () => void
}) {
  const t = useT()
  const [pages, setPages] = useState<EditorPage[]>(initial.length ? initial : [blankPage()])
  const [history, setHistory] = useState<EditorPage[][]>([])
  const [future, setFuture] = useState<EditorPage[][]>([])
  const [cur, setCur] = useState(0)
  const [tool, setTool] = useState<Tool>('pen')
  const [live, setLive] = useState<Pt[] | null>(null)
  const [zoom, setZoom] = useState(1)
  const svg = useRef<SVGSVGElement>(null)
  const drawing = useRef<Pt[] | null>(null)
  const anchor = useRef<HTMLSpanElement>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const wrap = useRef<HTMLDivElement>(null)
  const [host, setHost] = useState<Element | null>(null)
  const [room, setRoom] = useState<Pt>([0, 0])

  const page = pages[cur]
  const [w, h] = paperMm(page.size) ?? [210, 297]

  // Rendered into the Staff frame (its colours), above everything, with the page behind it held still.
  useLayoutEffect(() => {
    setHost(anchor.current?.closest('.ws-staff, .ws') ?? document.body)
  }, [])
  useEffect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  }, [])
  useEffect(() => { if (host) dialog.current?.focus() }, [host])

  // The page fits the drawing area at 100%; the zoom scales from there.
  useEffect(() => {
    const el = stage.current
    if (!el) return
    const measure = () => setRoom([el.clientWidth, el.clientHeight])
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [host])
  const fitW = Math.max(120, Math.min(room[0] - PAD, (room[1] - PAD) * (w / h)))
  const paperW = Math.round(fitW * zoom)
  const paperH = Math.round((fitW * zoom * h) / w)

  // ---- zoom at a point: the spot under the pointer (or the middle of the view) stays where it is ----
  const pendingAnchor = useRef<{ fx: number; fy: number; cx: number; cy: number } | null>(null)
  const zoomTo = (next: number, at?: { x: number; y: number }) => {
    const z = clampZoom(next)
    const el = svg.current
    const st = stage.current
    if (el && st) {
      const r = el.getBoundingClientRect()
      const s = st.getBoundingClientRect()
      const cx = at?.x ?? s.left + s.width / 2
      const cy = at?.y ?? s.top + s.height / 2
      pendingAnchor.current = { fx: (cx - r.left) / r.width, fy: (cy - r.top) / r.height, cx, cy }
    }
    setZoom(z)
  }
  useLayoutEffect(() => {
    const a = pendingAnchor.current
    const el = svg.current
    const st = stage.current
    pendingAnchor.current = null
    if (!a || !el || !st) return
    const r = el.getBoundingClientRect()
    st.scrollLeft += r.left + a.fx * r.width - a.cx
    st.scrollTop += r.top + a.fy * r.height - a.cy
  }, [paperW, paperH])
  const zoomRef = useRef(zoom)
  useLayoutEffect(() => { zoomRef.current = zoom })
  const zoomToRef = useRef(zoomTo)
  useLayoutEffect(() => { zoomToRef.current = zoomTo })

  // Ctrl + wheel (and a touchpad pinch, which the browser sends as one) zooms the page, never the browser.
  useEffect(() => {
    const el = dialog.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      if (!stage.current?.contains(e.target as Node)) return
      const factor = Math.exp(-Math.max(-50, Math.min(50, e.deltaY)) * 0.01)
      zoomToRef.current(zoomRef.current * factor, { x: e.clientX, y: e.clientY })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [host])

  // The customer's photo under the strokes, one set of links per paper size, asked for when first needed.
  const [bg, setBg] = useState<Partial<Record<PaperSize, (string | null)[] | 'loading' | 'error'>>>({})
  const [showBg, setShowBg] = useState(true)
  const [bgOpacity, setBgOpacity] = useState(0.5)
  const bgRetried = useRef<Set<PaperSize>>(new Set())
  const bgState = bg[page.size]
  useEffect(() => {
    if (!backdrop || !showBg || bgState !== undefined) return
    const size = page.size
    setBg((b) => ({ ...b, [size]: 'loading' }))
    backdrop(size).then(
      (urls) => setBg((b) => ({ ...b, [size]: urls })),
      () => setBg((b) => ({ ...b, [size]: 'error' })),
    )
  }, [backdrop, showBg, bgState, page.size])
  const bgUrl = showBg && Array.isArray(bgState) ? bgState[cur] ?? null : null
  // The links last 10 minutes: a picture that stops loading is asked for once more.
  const bgExpired = () => {
    if (bgRetried.current.has(page.size)) return setBg((b) => ({ ...b, [page.size]: 'error' }))
    bgRetried.current.add(page.size)
    setBg((b) => ({ ...b, [page.size]: undefined }))
  }
  // The chosen sheet under everything; a picture that fails leaves its colour (or the plain page).
  const [showPaper, setShowPaper] = useState(true)
  const [faceFailed, setFaceFailed] = useState(false)
  const hasPaper = !!paper && !!(paper.faceUrl || paper.toneHex)
  const sheetFill = showPaper && paper?.toneHex ? paper.toneHex : '#fbfaf5'
  const sheetFace = showPaper && paper?.faceUrl && !faceFailed ? paper.faceUrl : null
  let bgNote = ''
  if (backdrop && showBg) {
    if (bgState === 'loading' || bgState === undefined) bgNote = t('wk.bgLoading')
    else if (bgState === 'error') bgNote = t('wk.bgError')
    else if (!bgUrl) bgNote = t('wk.bgNone')
  }
  const strokeCount = pages.reduce((n, p) => n + p.strokes.length, 0)
  // Drawn strokes, a new or removed page or a new paper size are saved whole; what was drawn is recorded as redrawn.
  const asUpload = tracked && (pages.length !== initial.length
    || pages.some((p, i) => p.size !== initial[i]?.size || p.strokes.some((s) => !s.id)))

  const commit = (next: EditorPage[]) => {
    setHistory((hs) => [...hs.slice(-49), pages])
    setFuture([])
    setPages(next)
  }
  const patchPage = (i: number, change: (p: EditorPage) => EditorPage) => commit(pages.map((p, j) => (j === i ? change(p) : p)))

  // The pointer in page millimetres through the SVG's own screen matrix: it accounts for the viewBox being fitted inside
  // the box (centred, never stretched), so the pen lands exactly under the pointer at any zoom.
  const toMm = (e: React.PointerEvent): Pt => {
    const el = svg.current!
    const m = el.getScreenCTM()
    let x: number
    let y: number
    if (m) {
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse())
      x = p.x
      y = p.y
    } else {
      const r = el.getBoundingClientRect()
      x = ((e.clientX - r.left) / r.width) * w
      y = ((e.clientY - r.top) / r.height) * h
    }
    return [Math.min(w, Math.max(0, x)), Math.min(h, Math.max(0, y))]
  }

  const down = (e: React.PointerEvent<SVGSVGElement>) => {
    if (tool !== 'pen' || e.button > 0) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drawing.current = [toMm(e)]
    setLive(drawing.current)
  }
  const move = (e: React.PointerEvent<SVGSVGElement>) => {
    const pts = drawing.current
    if (!pts) return
    const p = toMm(e)
    const last = pts[pts.length - 1]
    if (Math.hypot(p[0] - last[0], p[1] - last[1]) < MIN_STEP_MM) return
    drawing.current = [...pts, p]
    setLive(drawing.current)
  }
  const up = () => {
    const pts = drawing.current
    drawing.current = null
    setLive(null)
    // A tap leaves one point; a stroke needs two.
    if (pts && pts.length >= 2) patchPage(cur, (p) => ({ ...p, strokes: [...p.strokes, { kind: 'manual', points: pts }] }))
  }
  const dropStroke = () => {
    drawing.current = null
    setLive(null)
  }

  // ---- moving the page: hand tool, middle button or Space + drag; two fingers pinch and move ----
  const [space, setSpace] = useState(false)
  const pan = useRef<{ id: number; x: number; y: number; sl: number; st: number } | null>(null)
  const [panning, setPanning] = useState(false)
  const touches = useRef(new Map<number, Pt>())
  const pinch = useRef<{ d: number; z: number; mx: number; my: number } | null>(null)
  const spread = () => {
    const [a, b] = [...touches.current.values()]
    return { d: Math.hypot(a[0] - b[0], a[1] - b[1]), mx: (a[0] + b[0]) / 2, my: (a[1] + b[1]) / 2 }
  }

  const stageDown = (e: React.PointerEvent<HTMLDivElement>) => {
    const st = stage.current!
    if (e.pointerType === 'touch') {
      touches.current.set(e.pointerId, [e.clientX, e.clientY])
      if (touches.current.size === 2) {
        // A second finger: this is a pinch, not a stroke.
        dropStroke()
        pan.current = null
        const s = spread()
        pinch.current = { d: s.d, z: zoomRef.current, mx: s.mx, my: s.my }
        e.stopPropagation()
        return
      }
    }
    if (tool === 'pan' || space || e.button === 1) {
      e.preventDefault()
      e.stopPropagation()
      st.setPointerCapture(e.pointerId)
      pan.current = { id: e.pointerId, x: e.clientX, y: e.clientY, sl: st.scrollLeft, st: st.scrollTop }
      setPanning(true)
    }
  }
  const stageMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const st = stage.current!
    if (e.pointerType === 'touch' && touches.current.has(e.pointerId)) {
      touches.current.set(e.pointerId, [e.clientX, e.clientY])
      const p = pinch.current
      if (p && touches.current.size >= 2) {
        e.stopPropagation()
        const s = spread()
        st.scrollLeft -= s.mx - p.mx
        st.scrollTop -= s.my - p.my
        p.mx = s.mx
        p.my = s.my
        if (p.d > 0) zoomTo(p.z * (s.d / p.d), { x: s.mx, y: s.my })
        return
      }
    }
    const pn = pan.current
    if (pn && pn.id === e.pointerId) {
      e.stopPropagation()
      st.scrollLeft = pn.sl - (e.clientX - pn.x)
      st.scrollTop = pn.st - (e.clientY - pn.y)
    }
  }
  const stageUp = (e: React.PointerEvent<HTMLDivElement>) => {
    touches.current.delete(e.pointerId)
    if (touches.current.size < 2) pinch.current = null
    if (pan.current?.id === e.pointerId) {
      pan.current = null
      setPanning(false)
    }
  }

  const erase = (index: number) => patchPage(cur, (p) => ({ ...p, strokes: p.strokes.filter((_, i) => i !== index) }))

  const undo = () => {
    const prev = history[history.length - 1]
    if (!prev) return
    setHistory(history.slice(0, -1))
    setFuture((f) => [...f, pages])
    setPages(prev)
    setCur((c) => Math.min(c, prev.length - 1))
  }
  const redo = () => {
    const next = future[future.length - 1]
    if (!next) return
    setFuture(future.slice(0, -1))
    setHistory((hs) => [...hs, pages])
    setPages(next)
    setCur((c) => Math.min(c, next.length - 1))
  }

  const addPage = () => {
    commit([...pages, blankPage(page.size)])
    setCur(pages.length)
  }
  const removePage = () => {
    commit(pages.filter((_, i) => i !== cur))
    setCur((c) => Math.max(0, c - 1))
  }

  // Shortcuts like a paint program; typing in a field is left alone. Ctrl +/-/0 zoom the page, not the browser.
  const keys = useRef<(e: KeyboardEvent) => void>(() => {})
  const onKey = (e: KeyboardEvent) => {
    const el = e.target as HTMLElement | null
    if (el?.closest('input, select, textarea')) return
    const mod = e.ctrlKey || e.metaKey
    const k = e.key.toLowerCase()
    if (k === ' ') {
      if (el?.closest('button')) return
      if (!e.repeat) setSpace(true)
    } else if (mod && k === 'z' && !e.shiftKey) undo()
    else if (mod && (k === 'y' || (k === 'z' && e.shiftKey))) redo()
    else if (k === '+' || k === '=') zoomTo(zoom * ZOOM_STEP)
    else if (k === '-' || k === '_') zoomTo(zoom / ZOOM_STEP)
    else if (k === '0') setZoom(1)
    else if (mod || e.altKey) return
    else if (k === 'p' || k === 'b') setTool('pen')
    else if (k === 'e') setTool('erase')
    else if (k === 'h') setTool('pan')
    else return
    e.preventDefault()
  }
  useLayoutEffect(() => { keys.current = onKey })
  useEffect(() => {
    const on = (e: KeyboardEvent) => keys.current(e)
    const off = (e: KeyboardEvent) => { if (e.key === ' ') setSpace(false) }
    const blur = () => setSpace(false)
    window.addEventListener('keydown', on)
    window.addEventListener('keyup', off)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', on)
      window.removeEventListener('keyup', off)
      window.removeEventListener('blur', blur)
    }
  }, [])

  // ---- the floating dock: starts at the bottom middle of the page area, can be dragged or folded ----
  const [dockAt, setDockAt] = useState<Pt | null>(null)
  const [dockOpen, setDockOpen] = useState(true)
  const dock = useRef<HTMLDivElement>(null)
  const dockDrag = useRef<{ id: number; dx: number; dy: number } | null>(null)
  const gripDown = (e: React.PointerEvent<HTMLElement>) => {
    const d = dock.current
    const area = wrap.current
    if (!d || !area) return
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    const r = d.getBoundingClientRect()
    dockDrag.current = { id: e.pointerId, dx: e.clientX - r.left, dy: e.clientY - r.top }
  }
  const gripMove = (e: React.PointerEvent<HTMLElement>) => {
    const g = dockDrag.current
    const d = dock.current
    const area = wrap.current
    if (!g || g.id !== e.pointerId || !d || !area) return
    const a = area.getBoundingClientRect()
    const x = Math.min(a.width - d.offsetWidth - 8, Math.max(8, e.clientX - a.left - g.dx))
    const y = Math.min(a.height - d.offsetHeight - 8, Math.max(8, e.clientY - a.top - g.dy))
    setDockAt([x, y])
  }
  const gripUp = () => { dockDrag.current = null }

  const withKey = (label: string, key: string) => t('wk.withKey', { label, key })
  const pct = Math.round(zoom * 100)

  const toolButtons = (cls: string, icon: number, labels: boolean) => (
    <>
      <button type="button" className={`${cls}${tool === 'pen' ? ' on' : ''}`} aria-pressed={tool === 'pen'} title={withKey(t('wk.toolPen'), 'P')} aria-label={labels ? undefined : t('wk.toolPen')} onClick={() => setTool('pen')}>
        <PencilSimple size={icon} />{labels && <span>{t('wk.toolPen')}</span>}
      </button>
      <button type="button" className={`${cls}${tool === 'erase' ? ' on' : ''}`} aria-pressed={tool === 'erase'} title={withKey(t('wk.toolErase'), 'E')} aria-label={labels ? undefined : t('wk.toolErase')} onClick={() => setTool('erase')}>
        <Eraser size={icon} />{labels && <span>{t('wk.toolErase')}</span>}
      </button>
      <button type="button" className={`${cls}${tool === 'pan' ? ' on' : ''}`} aria-pressed={tool === 'pan'} title={withKey(t('wk.toolPan'), 'H')} aria-label={labels ? undefined : t('wk.toolPan')} onClick={() => setTool('pan')}>
        <Hand size={icon} />{labels && <span>{t('wk.toolPan')}</span>}
      </button>
    </>
  )
  const historyButtons = (cls: string, icon: number, labels: boolean) => (
    <>
      <button type="button" className={cls} disabled={!history.length} title={withKey(t('wk.undo'), 'Ctrl+Z')} aria-label={labels ? undefined : t('wk.undo')} onClick={undo}>
        <ArrowCounterClockwise size={icon} />{labels && <span>{t('wk.undo')}</span>}
      </button>
      <button type="button" className={cls} disabled={!future.length} title={withKey(t('wk.redo'), 'Ctrl+Y')} aria-label={labels ? undefined : t('wk.redo')} onClick={redo}>
        <ArrowClockwise size={icon} />{labels && <span>{t('wk.redo')}</span>}
      </button>
    </>
  )
  const zoomButtons = (
    <>
      <button type="button" className="wk-dbtn" disabled={zoom <= ZOOM_MIN} title={withKey(t('wk.zoomOut'), 'Ctrl -')} aria-label={t('wk.zoomOut')} onClick={() => zoomTo(zoom / ZOOM_STEP)}>
        <MagnifyingGlassMinus size={18} />
      </button>
      <span className="wk-dzoom vh-mono">{pct}%</span>
      <button type="button" className="wk-dbtn" disabled={zoom >= ZOOM_MAX} title={withKey(t('wk.zoomIn'), 'Ctrl +')} aria-label={t('wk.zoomIn')} onClick={() => zoomTo(zoom * ZOOM_STEP)}>
        <MagnifyingGlassPlus size={18} />
      </button>
    </>
  )

  const studio = (
    <div ref={dialog} className="wk-studio" role="dialog" aria-modal="true" aria-label={t('wk.editorTitle')} tabIndex={-1}>
      <header className="wk-studio-head">
        <div className="wk-studio-title">
          <h4>{t('wk.editorTitle')}</h4>
          <span className="sd-sub">{t('wk.editorHelp')}</span>
        </div>
        <div className="wk-actions">
          <button type="button" className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={onCancel}>
            <X size={16} /> {t('wk.cancelEdit')}
          </button>
          <button type="button" className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || !strokeCount} onClick={() => onSave(pages)}>
            {t(busy ? 'wk.saving' : 'wk.saveVersion')}
          </button>
        </div>
      </header>

      <div className="wk-ribbon" role="toolbar" aria-label={t('wk.editorTool')}>
        <section className="wk-rgroup" aria-label={t('wk.grpTools')}>
          <div className="wk-rgroup-items">{toolButtons('wk-rbtn', 18, true)}</div>
        </section>

        <section className="wk-rgroup" aria-label={t('wk.grpHistory')}>
          <div className="wk-rgroup-items">{historyButtons('wk-rbtn', 18, false)}</div>
        </section>

        <section className="wk-rgroup" aria-label={t('wk.grpPage')}>
          <div className="wk-rgroup-items">
            <label className="wk-rfield">
              <span>{t('wk.paperSize')}</span>
              <select
                className="vh-select"
                value={page.size}
                disabled={!!page.strokes.length}
                title={page.strokes.length ? t('wk.sizeLocked') : undefined}
                onChange={(e) => patchPage(cur, (p) => ({ ...p, size: e.target.value as PaperSize }))}
              >
                {(SIZES.includes(page.size) ? SIZES : [page.size, ...SIZES]).map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
            <button type="button" className="wk-rbtn" disabled={!page.strokes.length} onClick={() => patchPage(cur, (p) => ({ ...p, strokes: [] }))}>
              <Trash size={18} /><span>{t('wk.clearPage')}</span>
            </button>
          </div>
        </section>

        {(hasPaper || backdrop) && (
          <section className="wk-rgroup" aria-label={t('wk.grpBackdrop')}>
            <div className="wk-rgroup-items wk-rgroup-backdrop">
              {hasPaper && (
                <label className="wk-editor-check" title={t('wk.paperShow', { name: paper!.name })}>
                  <input type="checkbox" checked={showPaper} onChange={(e) => setShowPaper(e.target.checked)} />
                  <span className="wk-sheet-dot" style={{ background: paper?.toneHex ?? '#fbfaf5' }} aria-hidden="true" />
                  <span className="wk-ellipsis">{t('wk.paperShow', { name: paper!.name })}</span>
                </label>
              )}
              {backdrop && (
                <>
                  <label className="wk-editor-check">
                    <input type="checkbox" checked={showBg} onChange={(e) => setShowBg(e.target.checked)} /> {t('wk.bgShow')}
                  </label>
                  <label className="wk-editor-check wk-range">
                    <span>{t('wk.bgOpacity')}</span>
                    <input
                      type="range" min={0.15} max={1} step={0.05} value={bgOpacity} disabled={!bgUrl}
                      onChange={(e) => setBgOpacity(Number(e.target.value))}
                    />
                  </label>
                </>
              )}
            </div>
          </section>
        )}
      </div>

      <div className="wk-studio-body">
        <aside className="wk-studio-side" aria-label={t('wk.editorPages')}>
          <div className="wk-studio-pages" role="tablist" aria-label={t('wk.editorPages')} aria-orientation="vertical">
            {pages.map((p, i) => (
              <button key={i} role="tab" type="button" aria-selected={i === cur} className={i === cur ? 'on' : ''} onClick={() => setCur(i)}>
                <span>{t('wk.pageN', { n: i + 1 })}</span> <span className="vh-mono">{p.strokes.length}</span>
              </button>
            ))}
          </div>
          <button type="button" className="wk-tool" disabled={pages.length >= MAX_PAGES} onClick={addPage}>
            <Plus size={18} /> <span>{t('wk.addPage')}</span>
          </button>
          {pages.length > 1 && (
            <button type="button" className="wk-tool" onClick={removePage}>
              <Trash size={18} /> <span>{t('wk.removePage')}</span>
            </button>
          )}
        </aside>

        <div ref={wrap} className="wk-studio-wrap">
          <div
            ref={stage}
            className={`wk-studio-stage${tool === 'pan' || space ? ' pan' : ''}${panning ? ' panning' : ''}`}
            onPointerDownCapture={stageDown}
            onPointerMoveCapture={stageMove}
            onPointerUpCapture={stageUp}
            onPointerCancelCapture={stageUp}
          >
            <div className="wk-studio-canvas">
              <svg
                ref={svg}
                className={`wk-paper${tool === 'erase' ? ' erase' : ''}${bgUrl ? ' has-bg' : ''}`}
                viewBox={`0 0 ${w} ${h}`}
                role="img"
                aria-label={t('wk.paperAria', { size: page.size, n: cur + 1 })}
                style={{ width: paperW, height: paperH }}
                onPointerDown={down}
                onPointerMove={move}
                onPointerUp={up}
                onPointerCancel={up}
              >
                <rect x="0" y="0" width={w} height={h} fill={sheetFill} />
                {sheetFace && (
                  <image href={sheetFace} x="0" y="0" width={w} height={h} preserveAspectRatio="none" pointerEvents="none" onError={() => setFaceFailed(true)} />
                )}
                {bgUrl && (
                  // The whole page, already in page millimetres: the photo's ink lies under the strokes drawn from it.
                  <image href={bgUrl} x="0" y="0" width={w} height={h} preserveAspectRatio="none" opacity={bgOpacity} pointerEvents="none" onError={bgExpired} />
                )}
                {page.strokes.map((s, i) => (
                  <g key={i}>
                    <polyline points={path(s.points)} className={`wk-stroke${s.kind === 'manual' ? '' : ' keep'}`} strokeWidth={PEN_MM} />
                    {tool === 'erase' && (
                      <polyline
                        points={path(s.points)}
                        className="wk-hit"
                        strokeWidth={HIT_MM * 2}
                        onPointerDown={() => erase(i)}
                        onPointerEnter={(e) => { if (e.buttons === 1) erase(i) }}
                      />
                    )}
                  </g>
                ))}
                {live && <polyline points={path(live)} className="wk-stroke" strokeWidth={PEN_MM} />}
              </svg>
            </div>
          </div>

          {/* Stays over the page whatever the zoom; fades while a stroke passes under it. */}
          <div
            ref={dock}
            className={`wk-dock${dockAt ? ' placed' : ''}${live ? ' quiet' : ''}${dockOpen ? '' : ' folded'}`}
            role="toolbar"
            aria-label={t('wk.dock')}
            style={dockAt ? { left: dockAt[0], top: dockAt[1] } : undefined}
          >
            <span
              className="wk-dock-grip"
              title={t('wk.dockMove')}
              aria-hidden="true"
              onPointerDown={gripDown}
              onPointerMove={gripMove}
              onPointerUp={gripUp}
              onPointerCancel={gripUp}
            >
              <DotsSixVertical size={18} />
            </span>
            {dockOpen && (
              <>
                {toolButtons('wk-dbtn', 20, false)}
                <span className="wk-dock-sep" />
                {historyButtons('wk-dbtn', 20, false)}
                <span className="wk-dock-sep" />
                {zoomButtons}
                <button type="button" className="wk-dbtn" title={withKey(t('wk.zoomFit'), 'Ctrl 0')} aria-label={t('wk.zoomFit')} disabled={zoom === 1} onClick={() => setZoom(1)}>
                  <FrameCorners size={20} />
                </button>
                <span className="wk-dock-sep" />
              </>
            )}
            <button
              type="button"
              className="wk-dbtn"
              aria-expanded={dockOpen}
              title={t(dockOpen ? 'wk.dockHide' : 'wk.dockShow')}
              aria-label={t(dockOpen ? 'wk.dockHide' : 'wk.dockShow')}
              onClick={() => setDockOpen((o) => !o)}
            >
              {dockOpen ? <X size={18} /> : <Toolbox size={20} />}
            </button>
          </div>
        </div>
      </div>

      <footer className="wk-studio-foot">
        <div className="wk-foot-notes">
          <span className="sd-sub" aria-live="polite">{strokeCount ? t('wk.strokeCount', { n: strokeCount }) : t('wk.editorEmpty')}</span>
          {bgNote && <span className="sd-sub" role="status">{bgNote}</span>}
          {asUpload && <span className="wk-warn" role="status">{t('wk.editorUploadNote')}</span>}
        </div>
        <div className="wk-foot-zoom">
          <span className="sd-sub wk-zoom-hint">{t('wk.zoomHint')}</span>
          {zoomButtons}
          <input
            type="range"
            className="wk-zoom-range"
            min={Math.log(ZOOM_MIN)}
            max={Math.log(ZOOM_MAX)}
            step={0.01}
            value={Math.log(zoom)}
            aria-label={t('wk.zoomLevel')}
            aria-valuetext={`${pct}%`}
            onChange={(e) => zoomTo(Math.exp(Number(e.target.value)))}
          />
        </div>
      </footer>
    </div>
  )

  return (
    <>
      <span ref={anchor} hidden />
      {host && createPortal(studio, host)}
    </>
  )
}
