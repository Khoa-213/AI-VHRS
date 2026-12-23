import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { PencilSimple } from '@phosphor-icons/react'
import type { Job, Run } from '../../services/async'
import { useAsync } from '../../hooks/useAsync'
import { useT } from '../../i18n'
import { getPapers, orderErrorKey, errText } from '../../services/orders'
import { ApiError } from '../../services/api'
import {
  COMPLEXITIES, adoptInk, editSketchStrokes, finalizeSketch, generateSketch, getInkSight, listSketches, patchSketch, retryInkSight,
  sketchBackdrops, sketchForEdit, strokeOrderWait, uploadTrajectory,
  type Complexity, type InkSight, type Sketch, type WorkOrder,
} from '../../services/workshop'
import { sketchNote } from '../../utils/sketchNotes'
import SketchEditor from './SketchEditor'
import PaperLightbox, { type LightboxSheet } from '../../components/ui/PaperLightbox'
import { blankPage, pagesFromDocument, pagesFromTrajectory, removedOnly, trajectoryFromPages, type EditorPage, type PaperSize } from './sketchPages'

const SIZES = ['', 'A6', 'A5', 'A4'] as const
/** The backend's limit of strokes in one edit (`MAX_SELECTION`). */
const EDIT_BATCH = 500

/** What the editor shows, and the version it opened (with its strokes as loaded) when it edits one. */
interface Editing { pages: EditorPage[]; base: { version: number; pages: EditorPage[] } | null }
// A call signature, not an arrow type: scripts/check-i18n.mjs reads an arrow followed by a generic as JSX text.
interface OpenEditor { (version: number): Promise<void> }

/** Preview links last 10 minutes; ask again before they run out. */
const REFRESH_MS = 8 * 60_000

const inkWorking = (ink: InkSight) => ink.state === 'PENDING' || ink.state === 'RUNNING'

/** How often to ask about InkSight's version: often while it is drawn, now and then while its machine is off. */
const inkPoll = (ink: InkSight | null) => {
  if (!ink?.offered) return undefined
  if (inkWorking(ink)) return ink.workerAlive ? 5_000 : 30_000
  return ink.imageUrls.length ? REFRESH_MS : undefined
}

/** Finalizing that waits for the GPU machine; asked again after `retrySec`. */
interface Waiting { version: number; retrySec: number; leftSec: number }

/** The AI sketch of an accepted order: generate versions, adjust complexity and notes, and finalize one (BR-22 needs this before a quotation). */
/** `tools`: the box at the end of the order where the buttons that make a sketch go; the versions stay here, at full width. */
export default function SketchPanel({ order, tools, onChanged }: { order: WorkOrder; tools: HTMLElement | null; onChanged: () => void }) {
  const t = useT()
  const list = useAsync(() => listSketches(order.id), [order.id], REFRESH_MS)
  const [size, setSize] = useState<(typeof SIZES)[number]>('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [detail, setDetail] = useState('')
  const [editing, setEditing] = useState<Editing | null>(null)
  const sketches = [...(list.data ?? [])].sort((a, b) => b.version - a.version)
  const unsupported = order.type === 'OT2_LEARNED_STYLE'

  // InkSight's version arrives minutes after the system's own, so it is asked for on its own, and only for the newest version.
  const latest = sketches[0]
  const inkFor = order.type === 'OT1_COPY_RESTORE' && latest && !latest.isFinal ? latest.version : null
  const inkStatus = useAsync<InkSight | null>(() => (inkFor === null ? Promise.resolve(null) : getInkSight(order.id, inkFor)), [order.id, inkFor], inkPoll)
  const ink = inkStatus.data?.offered && inkStatus.data.version === inkFor ? inkStatus.data : null
  const [waiting, setWaiting] = useState<Waiting | null>(null)
  const [notice, setNotice] = useState('')

  // A broken preview usually means its link expired. Ask once in a while, so a link that never works cannot loop.
  const lastRefresh = useRef(0)
  const refreshLinks = () => {
    if (Date.now() - lastRefresh.current < 30_000) return
    lastRefresh.current = Date.now()
    void list.reload()
    void inkStatus.reload()
  }

  const run = async (job: Job) => {
    if (busy) return
    setBusy(true)
    setErr('')
    setDetail('')
    setNotice('')
    try {
      if ((await job()) === false) return          // nothing was saved, so nothing to load again
      await list.reload()
      onChanged()
    } catch (e) {
      setErr(orderErrorKey(e))
      // UNSUPPORTED_CHARS lists the characters the single-line fonts cannot draw.
      if (e instanceof ApiError && e.details && !Array.isArray(e.details)) setDetail(JSON.stringify(e.details))
    } finally {
      setBusy(false)
    }
  }

  const finalize = async (version: number, skip = false) => {
    if (busy) return
    let wait: Waiting | null = null
    await run(async () => {
      try {
        const made = await finalizeSketch(order.id, version, skip)
        if (made.version > version) setNotice(t('wk.ink.finalNew', { v: made.version, from: version }))
      } catch (e) {
        const w = strokeOrderWait(e)
        if (!w) throw e
        wait = { version, ...w }
        return false
      }
      return true
    })
    setWaiting(wait)
  }

  // The latest `finalize`, so the timer does not call one that still sees the page as busy.
  const finalizeRef = useRef(finalize)
  finalizeRef.current = finalize
  useEffect(() => {
    if (!waiting) return
    const h = window.setTimeout(() => void finalizeRef.current(waiting.version), waiting.retrySec * 1000)
    return () => window.clearTimeout(h)
  }, [waiting])

  // InkSight's own strokes become a version of the order first; that version is then finalized, or opened in the editor.
  const takeInk = (version: number, next: 'finalize' | 'edit') => run(async () => {
    const made = await adoptInk(order.id, version)
    try {
      if (next === 'edit') await openEditor(made.version)
      else await finalizeSketch(order.id, made.version)
    } catch (e) {
      setNotice(t('wk.ink.adopted', { v: made.version }))          // it exists already, so the list must show it
      await list.reload()
      throw e
    }
    setNotice(t(next === 'edit' ? 'wk.ink.adopted' : 'wk.ink.finalInk', { v: made.version }))
  })
  const askInkAgain = (version: number) => run(async () => {
    await retryInkSight(order.id, version)
    await inkStatus.reload()
  })
  const locked = busy || !!waiting

  // The buttons that open it may be at the end of the page: bring the editor they open into view.
  const panel = useRef<HTMLElement>(null)
  const editorOpen = !!editing
  useEffect(() => {
    if (editorOpen) panel.current?.scrollIntoView({ block: 'start' })
  }, [editorOpen])

  // Removing strokes of a version is saved as edits of that version (`POST .../edit`, op delete), so its OT-1 regions
  // stay: a faithful restoration cannot be finalized without them (FAITHFUL_NEEDS_REGIONS). Any other change is saved
  // whole, naming the version it started from: the backend keeps the regions and marks what was drawn as redrawn.
  const saveEdit = async (ed: Editing, pages: EditorPage[]) => {
    const removed = ed.base ? removedOnly(ed.base.pages, pages) : null
    if (!ed.base || !removed) {
      await uploadTrajectory(order.id, trajectoryFromPages(pages), note, ed.base?.version)
      return
    }
    const why = (note.trim() || t('wk.editNoteRemove')).slice(0, 300)
    let version = ed.base.version
    for (const { ids } of removed) {
      for (let i = 0; i < ids.length; i += EDIT_BATCH) {
        version = (await editSketchStrokes(order.id, version, { op: 'delete', stroke_ids: ids.slice(i, i + EDIT_BATCH), note: why })).version
      }
    }
  }

  // OT-1: the customer's photos under the strokes, so the Staff trace the customer's own ink.
  const orderId = order.id
  const backdrop = useCallback((size: PaperSize) => sketchBackdrops(orderId, size), [orderId])
  // The sheet the customer chose (BE 7z-15): the editor draws on it, like the sketch pictures. Not in the catalog any more: plain page.
  const papers = useAsync(getPapers, [])
  const paper = papers.data?.find((p) => p.id === order.paperId) ?? null

  const openEditor = async (version: number) => {
    const { trajectory, document } = await sketchForEdit(order.id, version)
    const tracked = pagesFromDocument(document)
    setEditing(tracked ? { pages: tracked, base: { version, pages: tracked } } : { pages: pagesFromTrajectory(trajectory), base: null })
  }

  const toolbar = (
    <>
      <h3>{t('wk.sketch')}</h3>
      <p className="sd-sub">{t(unsupported ? 'wk.sketchOt2' : 'wk.sketchLede')}</p>
      {!unsupported && (
        <div className="wk-form">
          <label className="vh-label">
            {t('wk.paperSize')}
            <select className="vh-select" value={size} onChange={(e) => setSize(e.target.value as (typeof SIZES)[number])}>
              {SIZES.map((s) => <option key={s || 'auto'} value={s}>{s || t('wk.paperAuto')}</option>)}
            </select>
          </label>
          <label className="vh-label wk-grow">
            {t('wk.approach')}
            <input className="vh-input" value={note} maxLength={2000} placeholder={t('wk.approachPh')} onChange={(e) => setNote(e.target.value)} />
          </label>
        </div>
      )}
      <div className="wk-actions">
        {!unsupported && (
          <button className={`vh-btn vh-btn--${sketches.length ? 'ghost' : 'primary'} vh-btn--md`} disabled={locked} onClick={() => void run(() => generateSketch(order.id, {
            ...(size ? { paper_size: size } : {}),
            ...(note.trim() ? { approach_note: note.trim() } : {}),
            // A new seed gives another variation of the same input.
            ...(sketches.length ? { seed: Math.floor(Math.random() * 1_000_000) } : {}),
          }))}>
            {t(busy ? 'wk.generating' : sketches.length ? 'wk.regenerate' : 'wk.generate')}
          </button>
        )}
        <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={locked || !!editing} onClick={() => setEditing({ pages: [blankPage()], base: null })}>
          <PencilSimple size={16} /> {t('wk.draw')}
        </button>
      </div>
    </>
  )

  return (
    <section ref={panel} className="wk-block wk-versions" aria-label={t('wk.versions')}>
      {tools && createPortal(toolbar, tools)}
      <h3>{t('wk.versions')}</h3>
      {editing && (
        <SketchEditor
          initial={editing.pages}
          tracked={!!editing.base}
          backdrop={order.type === 'OT1_COPY_RESTORE' ? backdrop : undefined}
          paper={paper}
          busy={busy}
          onCancel={() => setEditing(null)}
          onSave={(pages) => void run(async () => {
            await saveEdit(editing, pages)
            setEditing(null)
          })}
        />
      )}
      {err && <p className="lg-error" role="alert">{errText(t, err)}{detail ? ` ${detail}` : ''}</p>}
      <p className="wk-ink-notice" role="status">{notice}</p>
      {list.loading && !list.data && <p className="sd-sub" role="status">{t('co.loading')}</p>}

      <div className="wk-sketches">
        {sketches.map((s) => (
          <SketchCard
            key={s.id}
            s={s}
            orderId={order.id}
            busy={locked || !!editing}
            run={run}
            onEdit={openEditor}
            onExpired={refreshLinks}
            ink={s.version === inkFor ? ink : null}
            onUseInk={(next) => void takeInk(s.version, next)}
            onRetryInk={() => void askInkAgain(s.version)}
            onFinalize={(skip) => void finalize(s.version, skip)}
            waiting={waiting?.version === s.version ? (
              <div className="wk-ink-wait">
                <p role="status">{t(waiting.leftSec > 0 ? 'wk.ink.waiting' : 'wk.ink.waitingSoon', { n: waiting.leftSec })}</p>
                <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy} onClick={() => setWaiting(null)}>{t('wk.ink.stopWaiting')}</button>
                <button type="button" className="vh-btn vh-btn--primary vh-btn--sm" disabled={busy} onClick={() => void finalize(s.version, true)}>{t('wk.ink.skip')}</button>
              </div>
            ) : null}
          />
        ))}
      </div>
      {list.data && !sketches.length && !unsupported && <p className="sd-sub">{t('wk.noSketch')}</p>}
    </section>
  )
}

/** The pages of one version; each opens large. */
function SketchPages({ urls, label, onExpired }: { urls: string[]; label: string; onExpired: () => void }) {
  const t = useT()
  const [large, setLarge] = useState<LightboxSheet[] | null>(null)
  return (
    <>
      {urls.map((u, i) => (
        <button
          key={u}
          type="button"
          className="wk-sketch-open"
          title={t('oa.openSketch')}
          aria-label={`${label}, ${t('opv.sketch', { n: i + 1 })}`}
          onClick={(e) => {
            const img = e.currentTarget.querySelector('img')
            const aspect = img?.naturalWidth && img.naturalHeight ? img.naturalWidth / img.naturalHeight : 0.707
            setLarge([{ key: u, src: u, href: u, alt: t('opv.sketch', { n: i + 1 }), label, from: img, aspect }])
          }}
        >
          <img src={u} alt={t('opv.sketch', { n: i + 1 })} onError={onExpired} />
          {urls.length > 1 && <span className="wk-sketch-pageno vh-mono" aria-hidden="true">{t('oa.page', { n: i + 1, total: urls.length })}</span>}
        </button>
      ))}
      {large && <PaperLightbox sheets={large} onClose={() => setLarge(null)} />}
    </>
  )
}

/** Every version has its own two buttons, right under its picture (owner 2026-12-23). `finalize` is left out for the final one. */
function VersionActions({ label, disabled, onEdit, onFinalize }: { label: string; disabled: boolean; onEdit?: () => void; onFinalize?: () => void }) {
  const t = useT()
  return (
    <div className="wk-sketch-actions" role="group" aria-label={label}>
      {onEdit && <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm" disabled={disabled} onClick={onEdit}>{t('wk.editVersion')}</button>}
      {onFinalize && <button type="button" className="vh-btn vh-btn--primary vh-btn--sm" disabled={disabled} onClick={onFinalize}>{t('wk.finalize')}</button>}
    </div>
  )
}

/**
 * InkSight's version beside the system's own. Until it arrives the box holds the same sheet, faded, so nothing moves when the
 * picture lands; the light going over it runs only while the GPU machine is really at work.
 */
function InkBox({ ink, sheets, busy, onEdit, onFinalize, onRetry, onExpired }: {
  ink: InkSight; sheets: string[]; busy: boolean; onEdit: () => void; onFinalize: () => void; onRetry: () => void; onExpired: () => void
}) {
  const t = useT()
  if (ink.available && ink.imageUrls.length) {
    return (
      <div className="wk-sketch-paper">
        <h4>{t('wk.ink.theirs')}</h4>
        <SketchPages urls={ink.imageUrls} label={t('wk.ink.theirs')} onExpired={onExpired} />
        <VersionActions label={t('wk.ink.theirs')} disabled={busy} onEdit={onEdit} onFinalize={onFinalize} />
        <p className="sd-sub">{t('wk.ink.words', { n: ink.wordsUsed ?? 0, total: ink.words ?? 0 })}</p>
      </div>
    )
  }
  // A faithful restoration: the same picture, written in another order. Finalizing it here applies that order.
  if (!ink.redraws && ink.state === 'READY') {
    return (
      <div className="wk-sketch-paper">
        <h4>{t('wk.ink.theirs')}</h4>
        <SketchPages urls={sheets} label={t('wk.ink.theirs')} onExpired={onExpired} />
        <VersionActions label={t('wk.ink.theirs')} disabled={busy} onEdit={onEdit} onFinalize={onFinalize} />
        <p className="sd-sub">{ink.orderChanged ? t('wk.ink.ordered', { n: ink.orderChanged, total: ink.orderWords ?? 0 }) : t('wk.ink.orderSame')}</p>
      </div>
    )
  }
  const working = inkWorking(ink)
  const live = working && ink.workerAlive
  const text = live ? (ink.state === 'RUNNING' ? (ink.redraws ? 'wk.ink.running' : 'wk.ink.ordering') : 'wk.ink.queued')
    : working ? 'wk.ink.offline'
      : ink.state === 'READY' ? 'wk.ink.none' : 'wk.ink.failed'
  return (
    <div className="wk-sketch-paper">
      <h4>{t('wk.ink.theirs')}</h4>
      <div className={`wk-ink-blank${live ? ' live' : ''}`} aria-busy={live}>
        {sheets[0] && <img src={sheets[0]} alt="" />}
        <div><p role="status">{t(text)}</p>{live && <i aria-hidden="true" />}</div>
      </div>
      {working && <VersionActions label={t('wk.ink.theirs')} disabled onEdit={onEdit} onFinalize={onFinalize} />}
      {live && <p className="sd-sub">{t('wk.ink.runningNote')}</p>}
      {!working && ink.state !== 'READY' && (
        <div className="wk-sketch-actions"><button type="button" className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy} onClick={onRetry}>{t('wk.ink.retry')}</button></div>
      )}
    </div>
  )
}

function SketchCard({ s, orderId, busy, run, onEdit, onExpired, ink, onUseInk, onRetryInk, onFinalize, waiting }: {
  s: Sketch; orderId: number; busy: boolean; run: Run; onEdit: OpenEditor; onExpired: () => void
  ink: InkSight | null; onUseInk: (next: 'finalize' | 'edit') => void; onRetryInk: () => void; onFinalize: (skip: boolean) => void; waiting: ReactNode
}) {
  const t = useT()
  const [note, setNote] = useState(s.note ?? '')
  const edit = () => void run(() => onEdit(s.version))
  // A faithful restoration has the same picture in both boxes: this one keeps the system's stroke order, InkSight's applies its own.
  const faithful = !!ink && !ink.redraws
  const own = (
    <div className="wk-sketch-paper">
      {ink && <h4>{t('wk.ink.ours')}</h4>}
      <SketchPages urls={s.imageUrls} label={t('ov.sketch', { v: s.version })} onExpired={onExpired} />
      {!s.imageUrls.length && <span className="sd-sub">{t('wk.out.noImage')}</span>}
      <VersionActions label={ink ? t('wk.ink.ours') : t('ov.sketch', { v: s.version })} disabled={busy} onEdit={edit} onFinalize={s.isFinal ? undefined : () => onFinalize(faithful)} />
      {faithful && <p className="sd-sub">{t('wk.ink.orderHint')}</p>}
      {ink?.redraws && inkWorking(ink) && !waiting && <p className="sd-sub">{t('wk.ink.finalizeHint')}</p>}
    </div>
  )
  return (
    <article className={`wk-sketch${s.isFinal ? ' final' : ''}${ink ? ' compare' : ''}`}>
      {ink ? (
        <div className="wk-ink-pair">
          {own}
          <InkBox ink={ink} sheets={s.imageUrls} busy={busy} onRetry={onRetryInk} onExpired={onExpired}
            onEdit={ink.redraws ? () => onUseInk('edit') : edit} onFinalize={ink.redraws ? () => onUseInk('finalize') : () => onFinalize(false)} />
        </div>
      ) : own}
      <div className="wk-sketch-body">
        <header>
          <b>{t('ov.sketch', { v: s.version })}</b>
          {s.isFinal && <span className="wk-final">{t('wk.final')}</span>}
        </header>
        <p className="sd-sub">{t('wk.out.imageLede')}</p>
        {(s.similarity !== null || s.writingSec !== null) && (
          <dl className="wk-rows">
            {s.similarity !== null && <div><dt>{t('wk.similarity')}</dt><dd>{Math.round(s.similarity * 100) / 100}%</dd></div>}
            {s.writingSec !== null && <div><dt>{t('wk.writingTime')}</dt><dd>{t('wk.minutes', { n: Math.max(1, Math.round(s.writingSec / 60)) })}</dd></div>}
          </dl>
        )}
        {s.warnings.map((w) => <p key={w} className="wk-warn">{sketchNote(t, w)}</p>)}
        <label className="vh-label">
          {t('wk.complexity')}
          <select
            className="vh-select"
            value={s.complexity ?? ''}
            disabled={busy}
            onChange={(e) => void run(() => patchSketch(orderId, s.version, { suggested_complexity: (e.target.value || null) as Complexity | null }))}
          >
            <option value="">{t('wk.complexity.auto')}</option>
            {COMPLEXITIES.map((c) => <option key={c} value={c}>{t(`cx.${c}`)}</option>)}
          </select>
        </label>
        <div className="wk-form">
          <label className="vh-label wk-grow">
            {t('wk.approach')}
            <input className="vh-input" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
          </label>
          <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy || note === (s.note ?? '')} onClick={() => void run(() => patchSketch(orderId, s.version, { approach_note: note.trim() || null }))}>{t('wk.saveNote')}</button>
        </div>
        {waiting}
      </div>
    </article>
  )
}
