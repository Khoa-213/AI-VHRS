import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useAsync } from '../../hooks/useAsync'
import { ApiError } from '../../services/api'
import { useLocale, useT } from '../../i18n'
import {
  adminStyles, approveStyle, previewStyleAdmin, rejectStyle, setStyleSample, styleCellImage, styleReview,
  type ReviewCell, type StyleReview as Review,
} from '../../services/manage'
import StylePreview from '../../components/handwriting/StylePreview'
import { ErrorLine, useRun } from './catalogKit'

const FILTERS = ['PENDING_REVIEW', 'APPROVED', 'REJECTED'] as const
type Filter = (typeof FILTERS)[number]

/** The strokes of one box, to scale: x-height units from the printed baseline, inside the box as printed. */
function Glyph({ cell, box }: { cell: ReviewCell; box: Review['box'] }) {
  const side = box.boxMm / box.xHeightMm
  const top = -box.baselineMm / box.xHeightMm
  return (
    <svg viewBox={`0 ${top} ${side} ${side}`} aria-hidden>
      <path d={`M0 0H${side} M0 -1H${side}`} className="sv-guide" />
      {cell.strokes.map((s, i) => (
        <polyline key={i} points={s.map((p) => `${p[0]},${p[1]}`).join(' ')} />
      ))}
    </svg>
  )
}

/** A box opened large, over the page (so it opens where the Manager is, not under a long grid). */
function BoxDialog({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  return (
    <dialog ref={ref} className="sv-dialog" aria-label={label} onClose={onClose}
      onClick={(e) => { if (e.target === e.currentTarget) ref.current?.close() }}>
      {children}
    </dialog>
  )
}

/** Every box of one style's sheet, page by page; a box opens large with its photo, and can be dropped while under review. */
function Sheet({ id, pending }: { id: number; pending: boolean }) {
  const t = useT()
  const [data, setData] = useState<Review | null>(null)
  const [page, setPage] = useState(1)
  const [onlyBad, setOnlyBad] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const [photo, setPhoto] = useState<{ cell: string; url: string | null; gone: boolean } | null>(null)
  const { busy, err, run } = useRun(() => {})

  useEffect(() => {
    void run(async () => setData(await styleReview(id)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  // the photo of the open box, fetched only when asked for
  useEffect(() => () => { if (photo?.url) URL.revokeObjectURL(photo.url) }, [photo])
  const showPhoto = (cell: string) => run(async () => {
    try {
      setPhoto({ cell, url: await styleCellImage(id, cell), gone: false })
    } catch (e) {
      if (e instanceof ApiError && e.code === 'PHOTO_PURGED') setPhoto({ cell, url: null, gone: true })
      else throw e
    }
  })

  const pageCells = useMemo(() => (data?.cells ?? []).filter((c) => c.pageNo === page), [data, page])
  if (!data) return <div className="sv"><ErrorLine err={err} /></div>

  const isBad = (c: ReviewCell) => c.status !== 'OK' || !!c.like
  const noteOf = (c: ReviewCell) => (c.rejected ? t('hs.cell.rejected') : c.status === 'OK' && c.like ? `${t('hs.cell.like', { like: c.like })}${c.writerConfirmed ? ` (${t('mg.sv.confirmed')})` : ''}` : t(`hs.cell.${c.status}`))
  const slips = data.cells.filter((c) => c.like && !c.rejected)
  const counts = {
    ok: data.cells.filter((c) => !isBad(c) && !c.rejected).length,
    bad: data.cells.filter(isBad).length,
    out: data.cells.filter((c) => c.rejected).length,
  }
  const shown = onlyBad ? pageCells.filter((c) => isBad(c) || c.rejected) : pageCells
  const cur = open ? data.cells.find((c) => c.cell === open) ?? null : null
  const missing = data.missing.map((m) => (/^[a-z_]+$/.test(m) && m.length > 1 ? t(`hs.mark.${m}`) : m))
  const toggle = (c: ReviewCell) => run(async () => setData(await setStyleSample(id, c.cell, !c.rejected)))

  return (
    <div className="sv">
      <ErrorLine err={err} />
      <p className="sv-sum">
        {t('mg.sv.counts', { ok: counts.ok, bad: counts.bad, out: counts.out })}
        {' · '}
        {t('hs.coverage', { pct: Math.round(data.coveragePct) })}
      </p>
      {!!missing.length && <p className="sv-sum sv-sum--warn">{t('mg.sv.missing', { list: missing.join(', ') })}</p>}
      {!!slips.length && (
        <p className="sv-sum sv-sum--warn">{t('mg.sv.slips', { list: slips.map((c) => `${t('mg.sv.slipItem', { char: c.char, like: c.like ?? '', n: c.pageNo })}${c.writerConfirmed ? ` (${t('mg.sv.confirmed')})` : ''}`).join(', ') })}</p>
      )}
      {!pending && <p className="sv-sum">{t('mg.sv.readOnly')}</p>}
      <div className="sv-try">
        <b>{t('hs.pv.title')}</b>
        <StylePreview key={data.cells.filter((c) => c.rejected).length} load={(text) => previewStyleAdmin(id, text)} auto />
      </div>
      <div className="sv-bar">
        <div className="sv-pages" role="tablist">
          {Array.from({ length: data.pagesTotal }, (_, k) => k + 1).map((n) => (
            <button key={n} type="button" role="tab" aria-selected={page === n} className={page === n ? 'on' : ''} onClick={() => { setPage(n); setOpen(null) }}>
              {t('hs.w.page', { n })}
            </button>
          ))}
        </div>
        <label className="sv-only"><input type="checkbox" checked={onlyBad} onChange={(e) => setOnlyBad(e.target.checked)} />{t('mg.sv.onlyBad')}</label>
      </div>

      <div className="sv-grid">
        {shown.map((c) => {
          const note = noteOf(c)
          return (
            <button key={c.cell} type="button" title={note} aria-label={`${c.char}, ${note}`} aria-pressed={open === c.cell}
              className={`sv-box${c.rejected ? ' is-out' : isBad(c) ? ' is-bad' : ''}${open === c.cell ? ' is-open' : ''}`}
              onClick={() => { setOpen(open === c.cell ? null : c.cell); setPhoto(null) }}>
              <span className="sv-char">{c.char}</span>
              <Glyph cell={c} box={data.box} />
              {(isBad(c) || c.rejected) && <small>{note}</small>}
            </button>
          )
        })}
        {!shown.length && <p className="sd-sub">{t('mg.sv.allGood')}</p>}
      </div>

      {cur && (
        <BoxDialog label={cur.char} onClose={() => { setOpen(null); setPhoto(null) }}>
        <div className="sv-detail">
          <div className="sv-big"><Glyph cell={cur} box={data.box} /></div>
          <div className="sv-photo">
            {photo?.cell === cur.cell && photo.url && <img src={photo.url} alt={t('mg.sv.photo')} />}
            {photo?.cell === cur.cell && photo.gone && <p className="sd-sub">{t('mg.sv.photoGone')}</p>}
            {photo?.cell !== cur.cell && (
              <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy} onClick={() => void showPhoto(cur.cell)}>{t('mg.sv.photo')}</button>
            )}
          </div>
          <div className="sv-act">
            <b>{cur.char}</b>
            <span className="sd-sub">{noteOf(cur)}</span>
            {pending && cur.status === 'OK' && (
              <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy} onClick={() => void toggle(cur)}>
                {t(cur.rejected ? 'mg.sv.restore' : 'mg.sv.reject')}
              </button>
            )}
            <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm" onClick={() => { setOpen(null); setPhoto(null) }}>{t('mg.sv.close')}</button>
          </div>
        </div>
        </BoxDialog>
      )}
    </div>
  )
}

/** Handwriting styles (FR-42): by state; each opens its sample sheet, box by box, before it is approved or turned down. */
export default function StyleReview() {
  const t = useT()
  const locale = useLocale()
  const [filter, setFilter] = useState<Filter>('PENDING_REVIEW')
  const list = useAsync(() => adminStyles(filter), [filter])
  const { busy, err, run } = useRun(() => void list.reload())
  const [reason, setReason] = useState<Record<number, string>>({})
  const [open, setOpen] = useState<number | null>(null)
  const pending = filter === 'PENDING_REVIEW'
  return (
    <section className="wk-block">
      <ErrorLine err={err} />
      <p className="sd-sub">{t('mg.stylesLede')}</p>
      <div className="sv-filter" role="tablist">
        {FILTERS.map((f) => (
          <button key={f} type="button" role="tab" aria-selected={filter === f} className={filter === f ? 'on' : ''} onClick={() => { setFilter(f); setOpen(null) }}>
            {t(`mg.sv.f.${f}`)}
          </button>
        ))}
      </div>
      {list.data && !list.data.length && <p className="sd-sub">{t(pending ? 'mg.stylesNone' : 'mg.sv.none')}</p>}
      <ul className="mg-rows">
        {(list.data ?? []).map((s) => (
          <li key={s.id}>
            <div className="mg-row">
              <span className="mg-name"><b>{s.name}</b><small>#{s.ownerId} · {new Date(s.createdAt).toLocaleDateString(locale)} · {s.coverage !== null ? `${s.coverage}%` : '–'} · {t(s.rightToUse ? 'mg.rightYes' : 'mg.rightNo')}</small></span>
              <button className="vh-btn vh-btn--ghost vh-btn--sm" aria-expanded={open === s.id} onClick={() => setOpen(open === s.id ? null : s.id)}>
                {t(open === s.id ? 'mg.sv.hide' : 'mg.sv.show')}
              </button>
              {pending && (
                <>
                  <input className="vh-input mg-reason" value={reason[s.id] ?? ''} placeholder={t('wk.rejectAdjustReason')} aria-label={t('wk.rejectAdjustReason')} onChange={(e) => setReason({ ...reason, [s.id]: e.target.value })} />
                  <button className="vh-btn vh-btn--primary vh-btn--sm" disabled={busy || !s.rightToUse} onClick={() => void run(() => approveStyle(s.id))}>{t('mg.sv.approve')}</button>
                  <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={busy || !(reason[s.id] ?? '').trim()} onClick={() => void run(() => rejectStyle(s.id, (reason[s.id] ?? '').trim()))}>{t('mg.sv.rejectStyle')}</button>
                </>
              )}
            </div>
            {open === s.id && <Sheet id={s.id} pending={pending} />}
          </li>
        ))}
      </ul>
    </section>
  )
}
