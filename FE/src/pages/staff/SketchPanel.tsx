import { useCallback, useRef, useState } from 'react'
import { PencilSimple } from '@phosphor-icons/react'
import type { Job, Run } from '../../services/async'
import { useAsync } from '../../hooks/useAsync'
import { useT } from '../../i18n'
import { getPapers, orderErrorKey, errText } from '../../services/orders'
import { ApiError } from '../../services/api'
import {
  COMPLEXITIES, editSketchStrokes, finalizeSketch, generateSketch, listSketches, patchSketch, sketchBackdrops, sketchForEdit, uploadTrajectory,
  type Complexity, type Sketch, type WorkOrder,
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

/** The AI sketch of an accepted order: generate versions, adjust complexity and notes, and finalize one (BR-22 needs this before a quotation). */
export default function SketchPanel({ order, onChanged }: { order: WorkOrder; onChanged: () => void }) {
  const t = useT()
  const list = useAsync(() => listSketches(order.id), [order.id], REFRESH_MS)
  const [size, setSize] = useState<(typeof SIZES)[number]>('')
  const file = useRef<HTMLInputElement>(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [detail, setDetail] = useState('')
  const [editing, setEditing] = useState<Editing | null>(null)
  const sketches = [...(list.data ?? [])].sort((a, b) => b.version - a.version)
  const unsupported = order.type === 'OT2_LEARNED_STYLE'

  // A broken preview usually means its link expired. Ask once in a while, so a link that never works cannot loop.
  const lastRefresh = useRef(0)
  const refreshLinks = () => {
    if (Date.now() - lastRefresh.current < 30_000) return
    lastRefresh.current = Date.now()
    void list.reload()
  }

  const run = async (job: Job) => {
    if (busy) return
    setBusy(true)
    setErr('')
    setDetail('')
    try {
      await job()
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

  return (
    <section className="wk-block" aria-label={t('wk.sketch')}>
      <h3>{t('wk.sketch')}</h3>
      <p className="sd-sub">{t(unsupported ? 'wk.sketchOt2' : 'wk.sketchLede')}</p>

      <div className="wk-actions">
        <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy || !!editing} onClick={() => setEditing({ pages: [blankPage()], base: null })}>
          <PencilSimple size={16} /> {t('wk.draw')}
        </button>
        <input
          ref={file}
          type="file"
          accept="application/json,.json"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0]
            e.target.value = ''
            if (!f) return
            void run(async () => uploadTrajectory(order.id, JSON.parse(await f.text()) as unknown, note))
          }}
        />
        <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy} onClick={() => file.current?.click()}>{t('wk.uploadTrajectory')}</button>
      </div>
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
          <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy} onClick={() => void run(() => generateSketch(order.id, {
            ...(size ? { paper_size: size } : {}),
            ...(note.trim() ? { approach_note: note.trim() } : {}),
            // A new seed gives another variation of the same input.
            ...(sketches.length ? { seed: Math.floor(Math.random() * 1_000_000) } : {}),
          }))}>
            {t(busy ? 'wk.generating' : sketches.length ? 'wk.regenerate' : 'wk.generate')}
          </button>
        </div>
      )}
      {err && <p className="lg-error" role="alert">{errText(t, err)}{detail ? ` ${detail}` : ''}</p>}
      {list.loading && !list.data && <p className="sd-sub" role="status">{t('co.loading')}</p>}

      <div className="wk-sketches">
        {sketches.map((s) => <SketchCard key={s.id} s={s} orderId={order.id} busy={busy || !!editing} run={run} onEdit={openEditor} onExpired={refreshLinks} />)}
      </div>
      {list.data && !sketches.length && !unsupported && <p className="sd-sub">{t('wk.noSketch')}</p>}
    </section>
  )
}

function SketchCard({ s, orderId, busy, run, onEdit, onExpired }: {
  s: Sketch; orderId: number; busy: boolean; run: Run; onEdit: OpenEditor; onExpired: () => void
}) {
  const t = useT()
  const [note, setNote] = useState(s.note ?? '')
  const [large, setLarge] = useState<LightboxSheet[] | null>(null)
  return (
    <article className={`wk-sketch${s.isFinal ? ' final' : ''}`}>
      <div className="wk-sketch-paper">
        {s.imageUrls.map((u, i) => (
          <button
            key={u}
            type="button"
            className="wk-sketch-open"
            title={t('oa.openSketch')}
            aria-label={t('opv.sketch', { n: i + 1 })}
            onClick={(e) => {
              const img = e.currentTarget.querySelector('img')
              const aspect = img?.naturalWidth && img.naturalHeight ? img.naturalWidth / img.naturalHeight : 0.707
              setLarge([{ key: u, src: u, href: u, alt: t('opv.sketch', { n: i + 1 }), label: t('ov.sketch', { v: s.version }), from: img, aspect }])
            }}
          >
            <img src={u} alt={t('opv.sketch', { n: i + 1 })} onError={onExpired} />
            {s.imageUrls.length > 1 && <span className="wk-sketch-pageno vh-mono" aria-hidden="true">{t('oa.page', { n: i + 1, total: s.imageUrls.length })}</span>}
          </button>
        ))}
        {large && <PaperLightbox sheets={large} onClose={() => setLarge(null)} />}
        {!s.imageUrls.length && <span className="sd-sub">{t('wk.out.noImage')}</span>}
      </div>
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
        <div className="wk-actions wk-sketch-foot">
          <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy} onClick={() => void run(() => onEdit(s.version))}>{t('wk.editVersion')}</button>
          {!s.isFinal && <button className="vh-btn vh-btn--primary vh-btn--sm" disabled={busy} onClick={() => void run(() => finalizeSketch(orderId, s.version))}>{t('wk.finalize')}</button>}
        </div>
      </div>
    </article>
  )
}
