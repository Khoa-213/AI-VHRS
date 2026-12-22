import { MagnifyingGlass, Plus, Warning } from '@phosphor-icons/react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useAsync } from '../../hooks/useAsync'
import { useT, useTn } from '../../i18n'
import { Link } from '../../router/router'
import { ApiError } from '../../services/api'
import {
  PEN_CATEGORIES, PEN_NO_PRESET, SURFACES, adminCompat, adminInks, adminPapers, adminPens, createInk, createPaper, createPen, deleteInk,
  deletePaper, deletePen, patchInk, patchPaper, patchPen, setCompat, setPaperPicture,
  type AdminInk, type AdminPaper, type AdminPen, type PenCategory,
} from '../../services/manage'
import { orderErrorKey } from '../../services/orders'
import { ErrorLine, decOnly, intOnly, refusedOrders } from './catalogKit'
import { faceOffShape, pictureErrorKey, usePicture } from './paperPictures'
import PictureDrop from './PictureDrop'
import SheetFields from './SheetFields'
import { SheetFace } from './SheetMargins'
import { emptySheet, n, nominal, sheetBody, sheetFromPaper, sheetProblem } from './sheetDraft'
import './materials.css'

/*
 * Paper, pens and ink colors are one chain for the customer (GET /catalog/suggest-materials): a paper offers only the
 * active pens ticked as compatible with it (paper_pen_compats, a missing row means "no"), and a pen is offered only
 * with its own active ink colors (ink_colors.pen_type_id); a pen without one is hidden.
 *
 * Owner 2026-12-05 (artifact "Giấy và bút, luồng mới"): an item opens read only; "Edit" puts everything editable into one
 * draft (fields, sheet, links, ink colors) saved by one button, with the changed fields marked and a guard before the
 * draft is thrown away. Stock is read only here: receipts and corrections live in the Stock tab, so the ledger always
 * adds up. A new item that is not yet orderable is still created, switched off, with the missing steps listed. Switching
 * off asks first; delete is refused while stock is left (checked here, inks of a pen included) or while an order,
 * a goods receipt or a measured profile uses the item (the backend's 409); such an item is stopped from sale instead.
 */

type Kind = 'paper' | 'pen'
type Filter = 'all' | 'issue' | 'off'
type Ctx = ReturnType<typeof useCatalog>
/** A question before an action. Without `ok` the body brings its own button (the delete form). */
type Ask = { title: string; body: ReactNode; ok?: string; danger?: boolean; run?: () => void } | null

function useCatalog() {
  const papers = useAsync(adminPapers, [])
  const pens = useAsync(adminPens, [])
  const inks = useAsync(() => adminInks(), [])
  const compat = useAsync(adminCompat, [])
  const reload = () => Promise.all([papers.reload(), pens.reload(), inks.reload(), compat.reload()])

  const links = useMemo(() => (compat.data ?? []).filter((c) => c.compatible), [compat.data])
  const allInks = useMemo(() => inks.data ?? [], [inks.data])
  const allPens = useMemo(() => pens.data ?? [], [pens.data])
  const inksOf = (penId: number) => allInks.filter((i) => i.penId === penId)
  const liveInks = (penId: number) => allInks.filter((i) => i.penId === penId && i.active)
  const pensOf = (paperId: number) => new Set(links.filter((l) => l.paperId === paperId).map((l) => l.penId))
  const papersOf = (penId: number) => new Set(links.filter((l) => l.penId === penId).map((l) => l.paperId))
  const penById = (id: number) => allPens.find((p) => p.id === id)
  /** A pen the customer can actually be offered: active and with at least one active ink color. */
  const orderable = (penId: number) => !!penById(penId)?.active && liveInks(penId).length > 0
  const orderablePens = (paperId: number) => [...pensOf(paperId)].filter(orderable)
  const paperIssue = (p: AdminPaper) => p.active && orderablePens(p.id).length === 0
  const penIssue = (p: AdminPen) => p.active && (papersOf(p.id).size === 0 || liveInks(p.id).length === 0)

  return {
    papers: papers.data ?? [], pens: allPens, loading: !papers.data || !pens.data || !inks.data || !compat.data,
    error: papers.error ?? pens.error ?? inks.error ?? compat.error,
    reload, inksOf, liveInks, pensOf, papersOf, orderable, orderablePens, paperIssue, penIssue,
  }
}

/** The backend has no DELETE route yet (same path as PATCH, so 405), or orders use the item (409). */
const deleteErr = (e: unknown) =>
  e instanceof ApiError && e.code === 'IN_USE' ? 'mg.del.inUse' : orderErrorKey(e)

const stockHref = (kind: 'PAPER' | 'PEN' | 'INK', id: number) => `/staff/catalog?tab=stock&item=${kind}:${id}`

export default function Materials() {
  const t = useT()
  const tn = useTn()
  const c = useCatalog()
  const [kind, setKind] = useState<Kind>('paper')
  const [sel, setSel] = useState<number | 'new' | null>(null)
  const [editing, setEditing] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [ask, setAsk] = useState<Ask>(null)
  const [note, setNote] = useState('')
  const [noteErr, setNoteErr] = useState('')

  // A draft is never lost without a word: leaving the page asks the browser, leaving the item asks here.
  useEffect(() => {
    if (!dirty) return
    const stop = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stop)
    return () => window.removeEventListener('beforeunload', stop)
  }, [dirty])
  const guard = (go: () => void) => {
    if (!dirty) return go()
    setAsk({
      title: t('mg.e.leaveTitle'), body: <p>{t('mg.e.leaveBody')}</p>, ok: t('mg.e.leaveOk'), danger: true,
      run: () => { setDirty(false); go() },
    })
  }
  const open = (k: Kind, id: number | 'new' | null, edit = false) => {
    setKind(k)
    setSel(id)
    setEditing(edit || id === 'new')
    setDirty(false)
    setNote('')
    setNoteErr('')
  }

  const match = (x: { name: string; code: string; active: boolean }, issue: boolean) =>
    (!q.trim() || `${x.name} ${x.code}`.toLowerCase().includes(q.trim().toLowerCase()))
    && (filter === 'all' || (filter === 'off' ? !x.active : issue))
  const papers = c.papers.filter((p) => match(p, c.paperIssue(p)))
  const pens = c.pens.filter((p) => match(p, c.penIssue(p)))
  const issues = kind === 'paper' ? c.papers.filter(c.paperIssue).length : c.pens.filter(c.penIssue).length
  const paper = kind === 'paper' && typeof sel === 'number' ? c.papers.find((p) => p.id === sel) : undefined
  const pen = kind === 'pen' && typeof sel === 'number' ? c.pens.find((p) => p.id === sel) : undefined
  const item = paper ?? pen

  const saved = (id: number, msg = '', err = '') => {
    setDirty(false)
    setEditing(false)
    setSel(id)
    setNote(msg)
    setNoteErr(err)
  }
  const toggle = (x: AdminPaper | AdminPen) => {
    const send = () => (kind === 'paper' ? patchPaper(x.id, { is_active: !x.active }) : patchPen(x.id, { is_active: !x.active }))
    const go = () => void send().then(() => { setNote(t(x.active ? 'mg.e.offDone' : 'mg.e.onDone', { name: x.name })); void c.reload() }, (e) => setNoteErr(orderErrorKey(e)))
    if (!x.active) return go()
    const n = kind === 'paper' ? c.pensOf(x.id).size : c.papersOf(x.id).size
    setAsk({
      title: t('mg.e.offTitle', { name: x.name }), ok: t('mg.e.off'), run: go,
      body: <ul><li>{t(kind === 'paper' ? 'mg.e.offNewPaper' : 'mg.e.offNewPen')}</li><li>{t('mg.e.offRunning')}</li><li>{t('mg.e.offLinks', { n })}</li></ul>,
    })
  }

  return (
    <div className="mt">
      <aside className="mt-list" aria-label={t('mg.tab.materials')}>
        <div className="mt-list-top">
          <div className="mt-seg" role="tablist">
            {(['paper', 'pen'] as const).map((k) => (
              <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? 'on' : ''} onClick={() => guard(() => open(k, null))}>
                {t(k === 'paper' ? 'mg.m.paper' : 'mg.m.pens')}
                <span className="mt-count">{k === 'paper' ? c.papers.length : c.pens.length}</span>
              </button>
            ))}
          </div>
          <button className="vh-btn vh-btn--primary vh-btn--sm mt-new" onClick={() => guard(() => open(kind, 'new'))}>
            <Plus size={14} weight="bold" aria-hidden />
            {t(kind === 'paper' ? 'mg.m.newPaper' : 'mg.m.newPen')}
          </button>
        </div>
        <label className="mt-search">
          <MagnifyingGlass size={16} aria-hidden />
          <input value={q} placeholder={t('mg.m.search')} aria-label={t('mg.m.search')} onChange={(e) => setQ(e.target.value)} />
        </label>
        <div className="mt-filters" role="group" aria-label={t('mg.m.filter')}>
          {(['all', 'issue', 'off'] as const).map((f) => (
            <button key={f} aria-pressed={filter === f} className={filter === f ? 'on' : ''} onClick={() => setFilter(f)}>
              {t(`mg.m.f.${f}`)}{f === 'issue' && issues > 0 ? ` · ${issues}` : ''}
            </button>
          ))}
        </div>

        {!!c.error && <ErrorLine err={orderErrorKey(c.error)} />}
        {c.loading && <p className="sd-sub" role="status">{t('co.loading')}</p>}
        <ul className="mt-items">
          {kind === 'paper' && papers.map((p) => (
            <li key={p.id}>
              <button className={`mt-item${sel === p.id ? ' on' : ''}${p.active ? '' : ' off'}`} aria-current={sel === p.id || undefined} onClick={() => guard(() => open('paper', p.id))}>
                <span className="mt-item-main">
                  <b>{tn(p.name)}</b>
                  <small>{p.code} · {p.size} · {p.gsm} gsm</small>
                </span>
                <span className="mt-item-side">
                  {!p.active ? <span className="mt-tag">{t('mg.e.stOff')}</span>
                    : c.paperIssue(p) ? <span className="mt-flag"><Warning size={12} weight="bold" aria-hidden />{t('mg.m.noLinkPaper')}</span>
                      : <span className="mt-tag">{t('mg.m.nPens', { n: c.orderablePens(p.id).length })}</span>}
                  <span className="mt-stock">{t('mg.inStock', { n: p.stock })}</span>
                </span>
              </button>
            </li>
          ))}
          {kind === 'pen' && pens.map((p) => (
            <li key={p.id}>
              <button className={`mt-item${sel === p.id ? ' on' : ''}${p.active ? '' : ' off'}`} aria-current={sel === p.id || undefined} onClick={() => guard(() => open('pen', p.id))}>
                <span className="mt-item-main">
                  <b>{tn(p.name)}</b>
                  <small>{p.code} · {t(`pen.${p.category}`)}</small>
                  <InkDots inks={c.liveInks(p.id)} />
                </span>
                <span className="mt-item-side">
                  {!p.active ? <span className="mt-tag">{t('mg.e.stOff')}</span>
                    : c.penIssue(p) ? <span className="mt-flag"><Warning size={12} weight="bold" aria-hidden />{t(c.papersOf(p.id).size === 0 ? 'mg.m.noLinkPen' : 'mg.m.noInk')}</span>
                      : <span className="mt-tag">{t('mg.m.nPapers', { n: c.papersOf(p.id).size })}</span>}
                  <span className="mt-stock">{t('mg.inStock', { n: p.stock })}</span>
                </span>
              </button>
            </li>
          ))}
          {!c.loading && (kind === 'paper' ? !papers.length : !pens.length) && <li className="sd-sub">{t('mg.m.empty')}</li>}
        </ul>
      </aside>

      <section className="wk-block mt-detail">
        {note && <p className="note-ok" role="status">{note}</p>}
        <ErrorLine err={noteErr} />
        {sel === 'new' && kind === 'paper' && <PaperEditor c={c} onDirty={setDirty} onSaved={saved} onCancel={() => guard(() => open(kind, null))} />}
        {sel === 'new' && kind === 'pen' && <PenEditor c={c} onDirty={setDirty} onSaved={saved} onCancel={() => guard(() => open(kind, null))} />}
        {paper && editing && <PaperEditor key={paper.id} c={c} paper={paper} onDirty={setDirty} onSaved={saved} onCancel={() => guard(() => open(kind, paper.id))} />}
        {pen && editing && <PenEditor key={pen.id} c={c} pen={pen} onDirty={setDirty} onSaved={saved} onCancel={() => guard(() => open(kind, pen.id))} />}
        {item && !editing && (
          <ItemActions
            item={item}
            onEdit={() => { setNote(''); setEditing(true) }}
            onToggle={() => toggle(item)}
            onDelete={() => setAsk(deleteAsk(t, kind, item, kind === 'pen' ? c.inksOf(item.id) : [], () => { setAsk(null); open(kind, null); setNote(t('mg.del.done', { name: item.name })); void c.reload() }))}
          />
        )}
        {paper && !editing && <PaperView c={c} paper={paper} />}
        {pen && !editing && <PenView c={c} pen={pen} />}
        {sel === null && <p className="mt-empty">{t('mg.m.pick')}</p>}
      </section>

      {ask && <Confirm ask={ask} onClose={() => setAsk(null)} />}
    </div>
  )
}

function InkDots({ inks }: { inks: AdminInk[] }) {
  if (!inks.length) return null
  return (
    <span className="mt-dots" aria-hidden>
      {inks.slice(0, 8).map((i) => <i key={i.id} style={{ background: i.hex ?? 'var(--ink3)' }} />)}
    </span>
  )
}

// ---------- dialogs ----------

function Confirm({ ask, onClose }: { ask: NonNullable<Ask>; onClose: () => void }) {
  const t = useT()
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div className="mt-scrim" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="mt-dlg" role="dialog" aria-modal="true" aria-labelledby="mt-dlg-title">
        <h3 id="mt-dlg-title">{ask.title}</h3>
        <div className="mt-dlg-body">{ask.body}</div>
        <div className="wk-actions mt-dlg-acts">
          <button className="vh-btn vh-btn--ghost vh-btn--sm" onClick={onClose} autoFocus>{t('mg.m.cancel')}</button>
          {ask.ok && <button className={`vh-btn vh-btn--sm ${ask.danger ? 'mt-btn-danger' : 'vh-btn--primary'}`} onClick={() => { onClose(); ask.run?.() }}>{ask.ok}</button>}
        </div>
      </div>
    </div>
  )
}

/** Delete one paper or pen: the consequences, then the code typed to confirm. Stock must be back to 0 first. */
function deleteAsk(t: ReturnType<typeof useT>, kind: Kind, x: AdminPaper | AdminPen, inks: AdminInk[], done: () => void): Ask {
  return {
    title: t(kind === 'paper' ? 'mg.del.paperTitle' : 'mg.del.penTitle', { name: x.name }), danger: true,
    body: <DeleteBody kind={kind} x={x} inks={inks} done={done} />,
  }
}

function DeleteBody({ kind, x, inks, done }: { kind: Kind; x: AdminPaper | AdminPen; inks: AdminInk[]; done: () => void }) {
  const t = useT()
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const stocked = inks.filter((i) => i.stock > 0)
  const blocked = x.stock > 0 || stocked.length > 0
  const go = async () => {
    setBusy(true)
    setErr('')
    try {
      await (kind === 'paper' ? deletePaper(x.id) : deletePen(x.id))
      done()
    } catch (e) {
      setErr(deleteErr(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <ul>
        <li>{t(kind === 'paper' ? 'mg.del.goneP' : 'mg.del.goneN')}</li>
        {kind === 'pen' && <li>{t('mg.del.inks')}</li>}
        <li>{t('mg.del.links')}</li>
        <li>{t('mg.del.orders')}</li>
        <li>{t('mg.del.final')}</li>
      </ul>
      {x.stock > 0 && (
        <p className="wk-warn">
          {t('mg.del.stock', { n: x.stock })} <Link to={stockHref(kind === 'paper' ? 'PAPER' : 'PEN', x.id)}>{t('mg.e.toStock')}</Link>
        </p>
      )}
      {stocked.length > 0 && (
        <p className="wk-warn">
          {t('mg.del.inkStock', { names: stocked.map((i) => `${i.name} (${i.stock})`).join(', ') })} <Link to={stockHref('INK', stocked[0].id)}>{t('mg.e.toStock')}</Link>
        </p>
      )}
      <label className="vh-label">
        {t('mg.del.type', { code: x.code })}
        <input className="vh-input" value={code} autoComplete="off" disabled={blocked} onChange={(e) => setCode(e.target.value)} />
      </label>
      <ErrorLine err={err} />
      <div className="wk-actions mt-dlg-acts">
        <button className="vh-btn vh-btn--sm mt-btn-danger" disabled={blocked || busy || code.trim() !== x.code} onClick={() => void go()}>{t('mg.del.ok')}</button>
      </div>
    </>
  )
}

// ---------- read only ----------

function ItemActions({ item, onEdit, onToggle, onDelete }: { item: AdminPaper | AdminPen; onEdit: () => void; onToggle: () => void; onDelete: () => void }) {
  const t = useT()
  return (
    <div className="mt-actions">
      <span className={`mt-state${item.active ? ' on' : ''}`}>{t(item.active ? 'mg.e.stOn' : 'mg.e.stOff')}</span>
      <span className="wk-grow" />
      <button className="vh-btn vh-btn--primary vh-btn--sm" onClick={onEdit}>{t('mg.e.edit')}</button>
      <button className="vh-btn vh-btn--ghost vh-btn--sm" onClick={onToggle}>{t(item.active ? 'mg.e.off' : 'mg.e.on')}</button>
      <button className="vh-btn vh-btn--ghost vh-btn--sm mt-btn-quiet-danger" onClick={onDelete}>{t('mg.del.btn')}</button>
    </div>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div className="mt-fact"><span>{label}</span><span className="mt-fact-row">{children}</span></div>
}

function StockFact({ kind, id, stock }: { kind: 'PAPER' | 'PEN'; id: number; stock: number }) {
  const t = useT()
  return (
    <Fact label={t('mg.stock')}>
      <b className="vh-mono">{stock}</b>
      <Link className="vh-link" to={stockHref(kind, id)}>{t('mg.e.toStock')}</Link>
    </Fact>
  )
}

function PaperView({ c, paper }: { c: Ctx; paper: AdminPaper }) {
  const t = useT()
  const tn = useTn()
  const [w, h] = paper.sheetMm ?? [paper.sheetW ?? 0, paper.sheetH ?? 0]
  const pens = c.pens.filter((p) => c.pensOf(paper.id).has(p.id))
  return (
    <>
      <header className="mt-head">
        <div>
          <h3>{tn(paper.name)}</h3>
          <p className="sd-sub">{paper.code} · {paper.size} · {t(`surface.${paper.surface}`)} · {paper.gsm} gsm</p>
        </div>
      </header>
      {c.paperIssue(paper) && <p className="wk-warn" role="status">{t('mg.m.warnPaper')}</p>}
      {(paper.imageUrl || paper.faceUrl) && (
        <div className="mt-shots">
          {paper.imageUrl && <figure><img src={paper.imageUrl} alt={t('mg.pic.photo')} /><figcaption>{t('mg.pic.photo')}</figcaption></figure>}
          {paper.faceUrl && !(w > 0 && h > 0) && <figure><img src={paper.faceUrl} alt={t('mg.pic.face')} /><figcaption>{t('mg.pic.face')}</figcaption></figure>}
          {paper.faceUrl && w > 0 && h > 0 && (
            <figure>
              <SheetFace picture={paper.faceUrl} w={w} h={h} label={t('mg.sh.drawing', { w, h })}
                margins={[paper.writing.marginTop, paper.writing.marginBottom, paper.writing.marginLeft, paper.writing.marginRight]}
                firstLine={paper.writing.firstLine} pitch={paper.writing.linePitch} />
              <figcaption>{t('mg.sh.faceRead')}</figcaption>
            </figure>
          )}
        </div>
      )}
      <div className="mt-facts">
        <Fact label={t('mg.price')}><b className="vh-mono">{paper.unitPrice.toLocaleString()}</b></Fact>
        <StockFact kind="PAPER" id={paper.id} stock={paper.stock} />
      </div>
      <div className="mt-sect">
        <h4>{t('mg.sh.title')}</h4>
        <p className="mt-sheet-now">
          <b>{t('mg.sh.now', { size: paper.size, orient: t(`mg.sh.${paper.orientation}`), w, h })}</b>
          <span className={`sh-tag${paper.measured ? '' : ' warn'}`}>{t(paper.measured ? 'mg.sh.isMeasured' : 'mg.sh.nominal')}</span>
          {paper.writing.linePitch !== null && paper.writing.firstLine !== null && (
            <span className="sh-tag">{t('mg.sh.ruledNow', { pitch: paper.writing.linePitch, first: paper.writing.firstLine })}</span>
          )}
        </p>
      </div>
      <div className="mt-sect">
        <h4>{t('mg.m.pensTitle')}</h4>
        <div className="mt-chips">
          {pens.map((p) => (
            <span key={p.id} className={`mt-chip${c.orderable(p.id) ? '' : ' off'}`}>
              <InkDots inks={c.liveInks(p.id)} />{tn(p.name)}{p.active ? '' : ` · ${t('mg.inactive')}`}
            </span>
          ))}
          {!pens.length && <span className="mt-flag">{t('mg.e.noneLinked')}</span>}
        </div>
      </div>
    </>
  )
}

function PenView({ c, pen }: { c: Ctx; pen: AdminPen }) {
  const t = useT()
  const tn = useTn()
  const papers = c.papers.filter((p) => c.papersOf(pen.id).has(p.id))
  const inks = c.inksOf(pen.id)
  return (
    <>
      <header className="mt-head">
        <div>
          <h3>{tn(pen.name)}</h3>
          <p className="sd-sub">{pen.code} · {t(`pen.${pen.category}`)} · {pen.widthMm} mm · {pen.fMin}/{pen.fTarget}/{pen.fMax}/{pen.fHard} N · {pen.vMax} mm/s</p>
        </div>
      </header>
      {c.penIssue(pen) && <p className="wk-warn" role="status">{t(c.papersOf(pen.id).size === 0 ? 'mg.m.warnPenPaper' : 'mg.m.warnPenInk')}</p>}
      {pen.presetForce && (
        <p className="mt-sheet-now"><span className="sh-tag warn">{t('mg.pen.preset')}</span><span className="sd-sub">{t('mg.pen.presetHint')}</span></p>
      )}
      <div className="mt-facts">
        <Fact label={t('mg.surcharge')}><b className="vh-mono">{pen.surcharge.toLocaleString()}</b></Fact>
        <StockFact kind="PEN" id={pen.id} stock={pen.stock} />
      </div>
      <div className="mt-sect">
        <h4>{t('mg.m.inksTitle')}</h4>
        <ul className="mt-inks">
          {inks.map((i) => (
            <li key={i.id} className={i.active ? '' : 'off'}>
              <div className="mt-ink">
                <span className="mt-swatch" style={{ background: i.hex ?? 'var(--ink3)' }} aria-hidden />
                <b className="mt-ink-name">{tn(i.name)}{i.active ? '' : ` · ${t('mg.inactive')}`}</b>
                <span className="vh-mono mg-stock">{i.unitPrice.toLocaleString()} ₫</span>
                <Link className="vh-link mg-stock" to={stockHref('INK', i.id)}>{t('mg.inStock', { n: i.stock })}</Link>
              </div>
            </li>
          ))}
          {!inks.length && <li className="sd-sub">{t('mg.e.noInks')}</li>}
        </ul>
      </div>
      <div className="mt-sect">
        <h4>{t('mg.m.papersTitle')}</h4>
        <div className="mt-chips">
          {papers.map((p) => <span key={p.id} className={`mt-chip${p.active ? '' : ' off'}`}>{tn(p.name)}{p.active ? '' : ` · ${t('mg.inactive')}`}</span>)}
          {!papers.length && <span className="mt-flag">{t('mg.e.noneLinked')}</span>}
        </div>
      </div>
    </>
  )
}

// ---------- the editor: one draft, one save ----------

type Ids = ReadonlySet<number>
const sameSet = (a: Ids, b: Ids) => a.size === b.size && [...a].every((x) => b.has(x))
const toggle = (s: Set<number>, id: number, on: boolean) => {
  const next = new Set(s)
  if (on) next.add(id)
  else next.delete(id)
  return next
}

/** Label with the "changed" mark: the field keeps a strong edge while it differs from what is saved. */
function Field({ label, changed, grow, children }: { label: string; changed?: boolean; grow?: boolean; children: ReactNode }) {
  return <label className={`vh-label${grow ? ' wk-grow' : ''}${changed ? ' mt-chg' : ''}`}>{label}{children}</label>
}

/** The sticky bar under the editor: what is pending, the list of what a new item still needs, Cancel and Save. */
function SaveBar({ isNew, changes, todo, busy, canSave, onCancel, onSave }: {
  isNew: boolean; changes: number; todo: [string, boolean][]; busy: boolean; canSave: boolean; onCancel: () => void; onSave: () => void
}) {
  const t = useT()
  const ready = todo.every(([, ok]) => ok)
  const missing = todo.filter(([, ok]) => !ok).length
  return (
    <div className="mt-bar">
      <span className="mt-bar-msg">
        {isNew ? t(ready ? 'mg.e.newReady' : 'mg.e.newDraft', { n: missing }) : changes ? t('mg.e.pending', { n: changes }) : t('mg.e.noChange')}
      </span>
      <button className="vh-btn vh-btn--ghost vh-btn--sm" onClick={onCancel} disabled={busy}>{t('mg.m.cancel')}</button>
      <button className="vh-btn vh-btn--primary vh-btn--sm" disabled={busy || !canSave} onClick={onSave}>
        {busy ? t('mg.sk.saving') : isNew ? t(ready ? 'mg.e.createOn' : 'mg.e.createOff') : t('mg.save')}
      </button>
    </div>
  )
}

function Todo({ items }: { items: [string, boolean][] }) {
  const t = useT()
  return (
    <div className="mt-sect">
      <h4>{t('mg.e.todoTitle')}</h4>
      <ul className="mt-todo">
        {items.map(([label, ok]) => <li key={label} className={ok ? 'done' : ''}><i aria-hidden>{ok ? '✓' : ''}</i>{label}</li>)}
      </ul>
    </div>
  )
}

function useDirty(n: number, onDirty: (v: boolean) => void) {
  useEffect(() => { onDirty(n > 0) }, [n, onDirty])
}

interface EditorProps { c: Ctx; onDirty: (v: boolean) => void; onSaved: (id: number, note?: string, err?: string) => void; onCancel: () => void }

function PaperEditor({ c, paper, onDirty, onSaved, onCancel }: EditorProps & { paper?: AdminPaper }) {
  const t = useT()
  const tn = useTn()
  const isNew = !paper
  const base = useMemo(() => ({
    name: paper?.name ?? '', gsm: String(paper?.gsm ?? 80), surface: paper?.surface ?? 'PLAIN', price: paper ? String(paper.unitPrice) : '',
    sheet: paper ? sheetFromPaper(paper) : emptySheet(), links: paper ? c.pensOf(paper.id) : new Set<number>(),
  }), [paper])
  const [d, setD] = useState(base)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [errNote, setErrNote] = useState('')                   // order codes of a refused sheet change (PAPER_SHEET_IN_USE)
  const set = (patch: Partial<typeof d>) => setD({ ...d, ...patch })

  const photo = usePicture(paper?.imageUrl ?? null)
  const face = usePicture(paper?.faceUrl ?? null)
  const pictures = [['image', photo], ['face', face]] as const

  const sheetChanged = JSON.stringify(sheetBody(d.sheet)) !== JSON.stringify(sheetBody(base.sheet))
  const chg = {
    name: d.name !== base.name, gsm: d.gsm !== base.gsm, surface: d.surface !== base.surface, price: d.price !== base.price,
    sheet: sheetChanged, links: !sameSet(d.links, base.links), photo: photo.changed, face: face.changed,
  }
  const changes = isNew ? (d.name || photo.changed || face.changed ? 1 : 0) : Object.values(chg).filter(Boolean).length
  useDirty(changes, onDirty)
  const [nw, nh] = nominal(d.sheet.size, d.sheet.orientation)
  const faceBad = faceOffShape(face, n(d.sheet.w) || nw, n(d.sheet.h) || nh)
  const sheetBad = sheetProblem(d.sheet, isNew)
  const todo: [string, boolean][] = [
    [t('mg.e.tName'), !!d.name.trim()], [t('mg.e.tPrice'), Number(d.price) > 0],
    [t('mg.e.tPen'), [...d.links].some(c.orderable)],
  ]
  const canSave = !!d.name.trim() && !sheetBad && !faceBad && (isNew || changes > 0)
  // The paper must exist (and have its final size) before a picture can be sent to it.
  const sendPictures = async (paperId: number) => {
    for (const [slot, p] of pictures) if (p.changed) await setPaperPicture(paperId, slot, p.file)
  }

  const save = async () => {
    setBusy(true)
    setErr('')
    setErrNote('')
    let id = paper?.id ?? null
    try {
      if (!paper) {
        const made = await createPaper({ ...sheetBody(d.sheet), name: d.name.trim(), gsm: Number(d.gsm) || 0, surface: d.surface, unit_price: Number(d.price) || 0 })
        id = made.id
        for (const pen of d.links) await setCompat(made.id, pen, true)
        const ready = todo.every(([, ok]) => ok)
        if (!ready) await patchPaper(made.id, { is_active: false })
        // A picture that fails does not undo the paper: it is opened with the reason, and the picture is added in Edit.
        const pictureErr = await sendPictures(made.id).then(() => '', pictureErrorKey)
        await c.reload()
        onSaved(made.id, t(pictureErr ? 'mg.pic.partial' : ready ? 'mg.e.madeOn' : 'mg.e.madeOff', { name: made.name }), pictureErr)
        return
      }
      const body: Parameters<typeof patchPaper>[1] = {}
      if (chg.name) body.name = d.name.trim()
      if (chg.gsm) body.gsm = Number(d.gsm) || 0
      if (chg.surface) body.surface = d.surface
      if (chg.price) body.unit_price = Number(d.price) || 0
      if (chg.sheet) {
        const s = sheetBody(d.sheet)
        Object.assign(body, s, paper.measured && s.sheet_width_mm === undefined ? { clear_measured_size: true } : {})
      }
      if (Object.keys(body).length) await patchPaper(paper.id, body)
      for (const pen of d.links) if (!base.links.has(pen)) await setCompat(paper.id, pen, true)
      for (const pen of base.links) if (!d.links.has(pen)) await setCompat(paper.id, pen, false)
      await sendPictures(paper.id)
      await c.reload()
      onSaved(paper.id, t('mg.e.saved', { n: changes }))
    } catch (e) {
      setErr(pictureErrorKey(e))
      setErrNote(refusedOrders(e))
      await c.reload()
      // A new paper that exists already but whose links failed: open it, the rest is finished there.
      if (!paper && id !== null) onSaved(id, t('mg.m.partial', { name: d.name.trim() }))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header className="mt-head"><h3>{isNew ? t('mg.m.newPaper') : t('mg.e.editing', { name: paper.name })}</h3></header>
      <ErrorLine err={err} note={errNote} />
      {isNew && <Todo items={todo} />}
      <div className="mt-top">
        <div className="mt-photo">
          <span>{t('mg.pic.photo')}</span>
          <PictureDrop draft={photo} label={t('mg.pic.photo')} className="mt-drop">
            {photo.shown ? <><img src={photo.shown} alt={t('mg.pic.photo')} /><span className="pd-over">{t('mg.pic.change')}</span></> : <><b>{t('mg.pic.pick')}</b><small>{t('mg.pic.limits')}</small></>}
          </PictureDrop>
          <p className="sd-sub">{t('mg.pic.photoHint')}</p>
        </div>
        <div className="mt-top-fields">
          <div className="wk-form">
            <Field label={t('mg.name')} grow changed={!isNew && chg.name}><input className="vh-input" value={d.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} /></Field>
            <Field label={t('mg.surface')} changed={!isNew && chg.surface}>
              <select className="vh-select" value={d.surface} onChange={(e) => set({ surface: e.target.value })}>{SURFACES.map((s) => <option key={s} value={s}>{t(`surface.${s}`)}</option>)}</select>
            </Field>
            <Field label={t('mg.gsm')} changed={!isNew && chg.gsm}><input className="vh-input" inputMode="numeric" value={d.gsm} onChange={(e) => set({ gsm: intOnly(e.target.value) })} /></Field>
            <Field label={t('mg.price')} changed={!isNew && chg.price}><input className="vh-input" inputMode="numeric" value={d.price} onChange={(e) => set({ price: intOnly(e.target.value) })} /></Field>
          </div>
          <p className="mt-note">{t(isNew ? 'mg.e.stockNew' : 'mg.e.stockHere')}</p>
        </div>
      </div>
      <div className={`mt-sect${!isNew && chg.sheet ? ' mt-sect-chg' : ''}`}>
        <h4>{t('mg.sh.title')}</h4>
        <SheetFields value={d.sheet} onChange={(sheet) => set({ sheet })} measureRequired={isNew} face={face} />
      </div>
      <div className={`mt-sect${!isNew && chg.links ? ' mt-sect-chg' : ''}`}>
        <h4>{t('mg.m.pensTitle')}</h4>
        <p className="sd-sub">{t('mg.e.linkHint')}</p>
        <ul className="mt-links">
          {c.pens.map((p) => (
            <li key={p.id}>
              <label className={`mt-link${d.links.has(p.id) ? ' on' : ''}${p.active ? '' : ' off'}`}>
                <input type="checkbox" checked={d.links.has(p.id)} onChange={(e) => set({ links: toggle(d.links, p.id, e.target.checked) })} />
                <span className="mt-link-main">
                  <b>{tn(p.name)}</b>
                  <small>{t(`pen.${p.category}`)}{p.active ? '' : ` · ${t('mg.inactive')}`}{c.liveInks(p.id).length ? '' : ` · ${t('mg.m.noInkShort')}`}</small>
                </span>
                <InkDots inks={c.liveInks(p.id)} />
              </label>
            </li>
          ))}
        </ul>
      </div>
      <SaveBar isNew={isNew} changes={changes} todo={todo} busy={busy} canSave={canSave} onCancel={onCancel} onSave={() => void save()} />
    </>
  )
}

interface InkDraft { key: string; id: number | null; name: string; hex: string; price: string; active: boolean; gone: boolean }
const inkDraft = (i: AdminInk): InkDraft => ({ key: `i${i.id}`, id: i.id, name: i.name, hex: i.hex ?? '#000000', price: String(i.unitPrice), active: i.active, gone: false })
let inkSeq = 0
const blankInk = (): InkDraft => ({ key: `n${++inkSeq}`, id: null, name: '', hex: '#1b2440', price: '0', active: true, gone: false })

function PenEditor({ c, pen, onDirty, onSaved, onCancel }: EditorProps & { pen?: AdminPen }) {
  const t = useT()
  const tn = useTn()
  const isNew = !pen
  const base = useMemo(() => ({
    name: pen?.name ?? '', category: (pen?.category ?? 'GEL') as PenCategory, width: String(pen?.widthMm ?? 0.5), surcharge: String(pen?.surcharge ?? 0),
    links: pen ? c.papersOf(pen.id) : new Set<number>(), inks: pen ? c.inksOf(pen.id).map(inkDraft) : [blankInk()],
  }), [pen])
  const [d, setD] = useState(base)
  const [force, setForce] = useState({ target: '0.8', min: '0.5', max: '1.2', hard: '1.6', vmax: '30' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const set = (patch: Partial<typeof d>) => setD({ ...d, ...patch })
  const setInk = (key: string, patch: Partial<InkDraft>) => set({ inks: d.inks.map((i) => (i.key === key ? { ...i, ...patch } : i)) })

  const old = (i: InkDraft) => base.inks.find((b) => b.key === i.key)
  const stockOf = (i: InkDraft) => (pen && i.id !== null ? c.inksOf(pen.id).find((x) => x.id === i.id)?.stock ?? 0 : 0)
  const inkChanged = (i: InkDraft) => {
    const o = old(i)
    return !o ? !!i.name.trim() : i.gone || o.name !== i.name || o.hex !== i.hex || o.price !== i.price || o.active !== i.active
  }
  const chg = {
    name: d.name !== base.name, category: d.category !== base.category, width: d.width !== base.width, surcharge: d.surcharge !== base.surcharge,
    links: !sameSet(d.links, base.links),
  }
  const inkChanges = d.inks.filter(inkChanged).length
  const changes = isNew ? (d.name ? 1 : 0) : Object.values(chg).filter(Boolean).length + inkChanges
  useDirty(changes, onDirty)

  // The backend has a force preset for most categories: the force band is typed only for a new pen that has none.
  const needsForce = isNew && PEN_NO_PRESET.includes(d.category)
  const [lo, mid, hi, max] = [Number(force.min), Number(force.target), Number(force.max), Number(force.hard)]
  const band = !needsForce || (lo > 0 && lo < mid && mid < hi && hi < max)
  const live = d.inks.filter((i) => !i.gone && i.name.trim())
  const todo: [string, boolean][] = [
    [t('mg.e.tName'), !!d.name.trim()], [t('mg.e.tInk'), live.some((i) => i.active)], [t('mg.e.tPaper'), d.links.size > 0],
  ]
  const canSave = !!d.name.trim() && Number(d.width) > 0 && band && (isNew || changes > 0)

  const save = async () => {
    setBusy(true)
    setErr('')
    let id = pen?.id ?? null
    const name = d.name.trim()
    try {
      if (!pen) {
        const made = await createPen({
          name, category: d.category, stroke_width_mm: Number(d.width), surcharge: Number(d.surcharge) || 0,
          ...(needsForce ? { f_target_n: mid, f_min_n: lo, f_max_n: hi, f_hard_n: max, v_max_mm_s: Number(force.vmax) } : {}),
        })
        id = made.id
        for (const i of live) {
          const ink = await createInk(made.id, { name: i.name.trim(), hex_code: i.hex, unit_price: Number(i.price) || 0 })
          if (!i.active) await patchInk(ink.id, { is_active: false })
        }
        for (const paperId of d.links) await setCompat(paperId, made.id, true)
        const ready = todo.every(([, ok]) => ok)
        if (!ready) await patchPen(made.id, { is_active: false })
        await c.reload()
        onSaved(made.id, t(ready ? 'mg.e.madeOn' : 'mg.e.madeOff', { name: made.name }))
        return
      }
      const body: Parameters<typeof patchPen>[1] = {}
      if (chg.name) body.name = name
      if (chg.category) body.category = d.category
      if (chg.width) body.stroke_width_mm = Number(d.width)
      if (chg.surcharge) body.surcharge = Number(d.surcharge) || 0
      if (Object.keys(body).length) await patchPen(pen.id, body)
      for (const i of d.inks) {
        const o = old(i)
        if (i.gone || !inkChanged(i)) continue
        if (!o || i.id === null) {
          const ink = await createInk(pen.id, { name: i.name.trim(), hex_code: i.hex, unit_price: Number(i.price) || 0 })
          if (!i.active) await patchInk(ink.id, { is_active: false })
          continue
        }
        const p: Parameters<typeof patchInk>[1] = {}
        if (o.name !== i.name) p.name = i.name.trim()
        if (o.hex !== i.hex) p.hex_code = i.hex
        if (o.price !== i.price) p.unit_price = Number(i.price) || 0
        if (o.active !== i.active) p.is_active = i.active
        await patchInk(i.id, p)
      }
      for (const paperId of d.links) if (!base.links.has(paperId)) await setCompat(paperId, pen.id, true)
      for (const paperId of base.links) if (!d.links.has(paperId)) await setCompat(paperId, pen.id, false)
      // Deleting an ink color comes last: until the backend has the route it fails, and everything else is saved.
      for (const i of d.inks) if (i.gone && i.id !== null) await deleteInk(i.id)
      await c.reload()
      onSaved(pen.id, t('mg.e.saved', { n: changes }))
    } catch (e) {
      setErr(deleteErr(e))
      await c.reload()
      if (!pen && id !== null) onSaved(id, t('mg.m.partial', { name }))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header className="mt-head"><h3>{isNew ? t('mg.m.newPen') : t('mg.e.editing', { name: pen.name })}</h3></header>
      <ErrorLine err={err} />
      {isNew && <Todo items={todo} />}
      <div className="wk-form">
        <Field label={t('mg.name')} grow changed={!isNew && chg.name}><input className="vh-input" value={d.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} /></Field>
        <Field label={t('mg.category')} changed={!isNew && chg.category}>
          <select className="vh-select" value={d.category} onChange={(e) => set({ category: e.target.value as PenCategory })}>{PEN_CATEGORIES.map((x) => <option key={x} value={x}>{t(`pen.${x}`)}</option>)}</select>
        </Field>
        <Field label={t('mg.width')} changed={!isNew && chg.width}><input className="vh-input" inputMode="decimal" value={d.width} onChange={(e) => set({ width: decOnly(e.target.value) })} /></Field>
        <Field label={t('mg.surcharge')} changed={!isNew && chg.surcharge}><input className="vh-input" inputMode="numeric" value={d.surcharge} onChange={(e) => set({ surcharge: intOnly(e.target.value) })} /></Field>
      </div>
      <p className="mt-note">{t(isNew ? 'mg.e.stockNew' : 'mg.e.stockHere')}</p>
      {isNew && (!needsForce ? <p className="sd-sub">{t('mg.pen.presetNew')}</p> : (
        <div className="mt-sect">
          <p className="wk-warn" role="status">{t('mg.pen.forceNeeded')}</p>
          <div className="wk-form">
            {(['min', 'target', 'max', 'hard', 'vmax'] as const).map((k) => (
              <label key={k} className="vh-label">
                {t({ min: 'mg.fMin', target: 'mg.fTarget', max: 'mg.fMax', hard: 'mg.fHard', vmax: 'mg.vMax' }[k])}
                <input className="vh-input" inputMode="decimal" value={force[k]} onChange={(e) => setForce({ ...force, [k]: decOnly(e.target.value) })} />
              </label>
            ))}
          </div>
          {!band && <p className="wk-warn">{t('mg.forceBand')}</p>}
        </div>
      ))}

      <div className={`mt-sect${!isNew && inkChanges ? ' mt-sect-chg' : ''}`}>
        <h4>{t('mg.m.inksTitle')}</h4>
        <p className="sd-sub">{t('mg.e.inkHint')}</p>
        <ul className="mt-inks">
          {d.inks.map((i) => (
            <li key={i.key} className={`${i.gone ? 'mt-gone' : ''}${i.id === null ? ' mt-new-ink' : ''}${!isNew && inkChanged(i) ? ' mt-chg-row' : ''}`}>
              <div className="mt-ink">
                <input className="mg-color" type="color" aria-label={t('mg.color')} value={i.hex} disabled={i.gone} onChange={(e) => setInk(i.key, { hex: e.target.value })} />
                <input className="vh-input mt-ink-input" value={i.name} maxLength={60} aria-label={t('mg.name')} placeholder={t('mg.e.inkName')} disabled={i.gone} onChange={(e) => setInk(i.key, { name: e.target.value })} />
                <label className="mg-inline">{t('mg.price')}
                  <input className="vh-input" inputMode="numeric" value={i.price} disabled={i.gone} onChange={(e) => setInk(i.key, { price: intOnly(e.target.value) })} />
                </label>
                <label className="wk-check"><input type="checkbox" checked={i.active} disabled={i.gone} onChange={(e) => setInk(i.key, { active: e.target.checked })} /> {t('mg.active')}</label>
                <button
                  disabled={stockOf(i) > 0}
                  className={`vh-btn vh-btn--ghost vh-btn--sm${i.gone ? '' : ' mt-btn-quiet-danger'}`}
                  onClick={() => (i.id === null ? set({ inks: d.inks.filter((x) => x.key !== i.key) }) : setInk(i.key, { gone: !i.gone }))}
                >{t(i.gone ? 'mg.e.undo' : 'co.remove')}</button>
              </div>
              {stockOf(i) > 0 && <small className="mt-note">{t('mg.del.inkKeep', { n: stockOf(i) })} <Link className="vh-link" to={stockHref('INK', i.id!)}>{t('mg.e.toStock')}</Link></small>}
            </li>
          ))}
        </ul>
        <button className="vh-btn vh-btn--ghost vh-btn--sm wk-self" onClick={() => set({ inks: [...d.inks, blankInk()] })}>
          <Plus size={14} aria-hidden />{t('mg.addInk')}
        </button>
      </div>

      <div className={`mt-sect${!isNew && chg.links ? ' mt-sect-chg' : ''}`}>
        <h4>{t('mg.m.papersTitle')}</h4>
        <p className="sd-sub">{t('mg.e.linkHint')}</p>
        <ul className="mt-links">
          {c.papers.map((p) => (
            <li key={p.id}>
              <label className={`mt-link${d.links.has(p.id) ? ' on' : ''}${p.active ? '' : ' off'}`}>
                <input type="checkbox" checked={d.links.has(p.id)} onChange={(e) => set({ links: toggle(d.links, p.id, e.target.checked) })} />
                <span className="mt-link-main">
                  <b>{tn(p.name)}</b>
                  <small>{p.size} · {t(`surface.${p.surface}`)} · {p.gsm} gsm{p.active ? '' : ` · ${t('mg.inactive')}`}</small>
                </span>
              </label>
            </li>
          ))}
        </ul>
      </div>
      <SaveBar isNew={isNew} changes={changes} todo={todo} busy={busy} canSave={canSave} onCancel={onCancel} onSave={() => void save()} />
    </>
  )
}
