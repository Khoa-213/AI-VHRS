import { CheckCircle, Eye, EyeSlash, PencilSimple, Trash, UploadSimple } from '@phosphor-icons/react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import Shell from '../../components/ws/Shell'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import { Link } from '../../router/router'
import { errText, orderErrorKey } from '../../services/orders'
import {
  deletePost, postFromPhoto, showcaseCandidates, showcasePosts, updatePost,
  type PostFields, type ShowcaseCandidate, type ShowcasePost,
} from '../../services/showcase'
import { useUser } from '../../store/store'
import { Chip, Panel, Period } from './managerKit'
import './showcase.css'

const TABS = ['photos', 'posts'] as const
const TITLE_MAX = 200
const DESC_MAX = 2000
const ORDER_MAX = 100000

/** A step that ends with the sentence to show. */
interface Job { (): Promise<string> }
/** Saves the form; throws the API error to show. */
interface Saver { (f: PostFields): Promise<void> }
/** A whole number from 0 to `ORDER_MAX`. */
const validOrder = (n: number) => Number.isInteger(n) && n === Math.min(ORDER_MAX, Math.max(0, n))

/**
 * The home page's showcase, Staff and Manager (`/staff/showcase`, `BE/docs/FE_API_GUIDE.md` 7o and 7o-2).
 * "Order photos": QC-passed photos of accepted orders whose customer allows the home page; the workshop picks one, writes a
 * title (and a description) and posts it; the backend copies the picture. Nothing is posted by itself. "On the home page":
 * every post, hidden ones included, to show or hide, edit or delete. A post of an order whose customer withdrew stays
 * hidden (409 `SHOWCASE_CONSENT_REQUIRED`). The home page never shows the order, the code or the customer.
 */
export default function ShowcaseManager() {
  const t = useT()
  const locale = useLocale()
  const user = useUser()
  const manager = user?.apiRole === 'MANAGER'
  const [tab, setTab] = useState<(typeof TABS)[number]>('photos')
  const [more, setMore] = useState<ShowcaseCandidate[]>([])
  const [next, setNext] = useState<number | null | undefined>(undefined)
  const photos = useAsync(async () => {
    const r = await showcaseCandidates()
    setMore([]); setNext(r.nextBeforeId)
    return r.items
  }, [])
  const posts = useAsync(showcasePosts, [])
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState('')
  const [done, setDone] = useState('')
  const [posting, setPosting] = useState<ShowcaseCandidate | null>(null)
  const [editing, setEditing] = useState<ShowcasePost | null>(null)

  const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(locale, { day: 'numeric', month: 'short', year: 'numeric' }) : '–')
  const run = async (key: string, job: Job) => {
    if (busy) return
    setBusy(key); setErr(''); setDone('')
    try {
      setDone(await job())
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(null)
    }
  }
  const loadMore = () => run('more', async () => {
    const r = await showcaseCandidates(next)
    setMore((m) => [...m, ...r.items]); setNext(r.nextBeforeId)
    return ''
  })

  // One card per order: its close-up of the writing (owner 2026-12-08) or, as QC sends one photo since 2026-12-24, that photo.
  const allPhotos = [...(photos.data ?? []), ...more]
    .filter((c, _, all) => c.photoId === (all.find((o) => o.orderId === c.orderId && o.kind === 'CLOSE_UP') ?? all.find((o) => o.orderId === c.orderId))?.photoId)
  const list = posts.data ?? []
  const shown = list.filter((p) => p.visible).length

  return (
    <Shell area={manager ? 'manager' : 'staff'} active="showcase" loading={!photos.data && !photos.error && !posts.data && !posts.error} title={t('scm.title')} lede={t('scm.lede')}>
      <div className="scm">
        <Period options={TABS} value={tab} onChange={setTab} label={t('scm.title')}
          text={(v) => (v === 'photos' ? t('scm.tab.photos', { n: allPhotos.length }) : t('scm.tab.posts', { n: shown, total: list.length }))} />
        {err && <p className="lg-error" role="alert">{err}</p>}
        {done && <p className="scm-ok" role="status"><CheckCircle size={16} weight="fill" aria-hidden />{done}</p>}

        {tab === 'photos' && (
          <Panel title={t('scm.photos.title')} sub={t('scm.photos.sub')}>
            {!!photos.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(photos.error))}</p>}
            {photos.data && !allPhotos.length && <div className="scm-empty"><b>{t('scm.photos.none')}</b><span>{t('scm.photos.noneHelp')}</span></div>}
            <div className="scm-grid">
              {allPhotos.map((c) => (
                <article key={c.photoId} className="scm-card" aria-label={t('scm.photos.aria', { code: c.orderCode })}>
                  <div className="scm-pic">{c.url ? <img src={c.url} alt={t('scm.photos.alt', { code: c.orderCode })} loading="lazy" /> : <span className="sub">{t('scm.noPicture')}</span>}</div>
                  <div className="scm-body">
                    <div className="scm-head">
                      <Link to={`/staff/review/${c.orderId}`} className="vh-link">{c.orderCode}</Link>
                      {c.postIds.length
                        ? <Chip tone="good" icon={<CheckCircle size={14} weight="fill" aria-hidden />}>{t('scm.photos.posted')}</Chip>
                        : <Chip tone="mute">{t('scm.photos.notPosted')}</Chip>}
                    </div>
                    <p className="sub">{t(`ot.${c.orderType}`)}</p>
                    <p className="sub">{t('scm.photos.taken', { when: day(c.takenAt) })} · {t('scm.photos.consent', { when: day(c.consentAt) })}</p>
                    <button type="button" className="btn sm acc" disabled={!c.url || !!busy} onClick={() => { setPosting(c); setErr(''); setDone('') }}>
                      <UploadSimple size={16} aria-hidden />{t(c.postIds.length ? 'scm.photos.postAgain' : 'scm.photos.post')}
                    </button>
                  </div>
                </article>
              ))}
            </div>
            {next ? <button type="button" className="btn ghost sm" disabled={!!busy} onClick={() => void loadMore()}>{t(busy === 'more' ? 'scm.working' : 'scm.photos.more')}</button> : null}
          </Panel>
        )}

        {tab === 'posts' && (
          <Panel title={t('scm.posts.title')} sub={t('scm.posts.sub')}>
            {!!posts.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(posts.error))}</p>}
            {posts.data && !list.length && <div className="scm-empty"><b>{t('scm.posts.none')}</b></div>}
            <div className="scm-grid">
              {list.map((p) => (
                <article key={p.id} className={`scm-card${p.visible ? '' : ' off'}`} aria-label={p.title}>
                  <div className="scm-pic">{(p.sketchUrl ?? p.imageUrl) ? <img src={(p.sketchUrl ?? p.imageUrl)!} alt={p.title} loading="lazy" /> : <span className="sub">{t('scm.noPicture')}</span>}</div>
                  <div className="scm-body">
                    <div className="scm-head">
                      <b className="scm-title">{p.title}</b>
                      {p.visible
                        ? <Chip tone="good" icon={<Eye size={14} aria-hidden />}>{t('scm.posts.shown')}</Chip>
                        : <Chip tone="mute" icon={<EyeSlash size={14} aria-hidden />}>{t('scm.posts.hidden')}</Chip>}
                    </div>
                    {p.description && <p className="scm-desc">{p.description}</p>}
                    {p.sketchUrl && p.imageUrl && (
                      <p className="sub">{t('scm.posts.sketchHung')} <a className="vh-link" href={p.imageUrl} target="_blank" rel="noreferrer">{t('scm.posts.seePhoto')}</a></p>
                    )}
                    <p className="sub">
                      {p.orderType ? `${t(`ot.${p.orderType}`)} · ` : ''}{t('scm.posts.order', { n: p.sortOrder })} · {day(p.createdAt)}
                    </p>
                    <p className="sub">
                      {p.orderId ? <Link to={`/staff/review/${p.orderId}`} className="vh-link">{t('scm.posts.fromOrder')}</Link> : t('scm.posts.uploaded')}
                    </p>
                    <div className="scm-actions">
                      <button type="button" className="btn ghost sm" disabled={!!busy}
                        onClick={() => void run(`vis-${p.id}`, async () => { await updatePost(p.id, { visible: !p.visible }); await posts.reload(); return t(p.visible ? 'scm.posts.hiddenDone' : 'scm.posts.shownDone') })}>
                        {p.visible ? <EyeSlash size={16} aria-hidden /> : <Eye size={16} aria-hidden />}{t(busy === `vis-${p.id}` ? 'scm.working' : p.visible ? 'scm.posts.hide' : 'scm.posts.show')}
                      </button>
                      <button type="button" className="btn ghost sm" disabled={!!busy} onClick={() => { setEditing(p); setErr(''); setDone('') }}>
                        <PencilSimple size={16} aria-hidden />{t('scm.posts.edit')}
                      </button>
                      <button type="button" className="btn ghost sm scm-danger" disabled={!!busy}
                        onClick={() => { if (window.confirm(t('scm.posts.deleteConfirm', { title: p.title }))) void run(`del-${p.id}`, async () => { await deletePost(p.id); await Promise.all([posts.reload(), photos.reload()]); return t('scm.posts.deleted') }) }}>
                        <Trash size={16} aria-hidden />{t(busy === `del-${p.id}` ? 'scm.working' : 'scm.posts.delete')}
                      </button>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          </Panel>
        )}
      </div>

      {posting && (
        <PostForm
          heading={t('scm.form.postTitle', { code: posting.orderCode })}
          picture={posting.url}
          start={{ title: '', description: null, visible: true, sortOrder: 0 }}
          submit={t('scm.form.post')}
          onClose={() => setPosting(null)}
          onSave={async (f) => {
            await postFromPhoto(posting.photoId, f)
            await Promise.all([photos.reload(), posts.reload()])
            setPosting(null)
            setDone(t(f.visible ? 'scm.form.postedShown' : 'scm.form.postedHidden'))
          }}
        />
      )}
      {editing && (
        <PostForm
          heading={t('scm.form.editTitle')}
          picture={editing.imageUrl}
          start={{ title: editing.title, description: editing.description, visible: editing.visible, sortOrder: editing.sortOrder }}
          submit={t('scm.form.save')}
          onClose={() => setEditing(null)}
          onSave={async (f) => {
            await updatePost(editing.id, f)
            await posts.reload()
            setEditing(null)
            setDone(t('scm.form.saved'))
          }}
        />
      )}
    </Shell>
  )
}

/** Title (required), description, order on the page and shown / hidden, in a modal dialog over the picture. */
function PostForm({ heading, picture, start, submit, onClose, onSave }: {
  heading: string; picture: string | null; start: PostFields; submit: string; onClose: () => void; onSave: Saver
}) {
  const t = useT()
  const [title, setTitle] = useState(start.title)
  const [desc, setDesc] = useState(start.description ?? '')
  const [visible, setVisible] = useState(start.visible)
  const [order, setOrder] = useState(String(start.sortOrder))
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const box = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = box.current
    if (d && !d.open) d.showModal()
    return () => { if (d?.open) d.close() }
  }, [])
  const sortOrder = Number(order)
  const okOrder = order.trim() !== '' && validOrder(sortOrder)
  const ok = title.trim().length > 0 && okOrder

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!ok || busy) return
    setBusy(true); setErr('')
    try {
      await onSave({ title: title.trim(), description: desc.trim() || null, visible, sortOrder })
    } catch (x) {
      setErr(errText(t, orderErrorKey(x)))
      setBusy(false)
    }
  }

  return (
    <dialog ref={box} className="scm-dialog" aria-label={heading} onCancel={(e) => { e.preventDefault(); if (!busy) onClose() }}>
      <form className="scm-form" onSubmit={(e) => void save(e)}>
        <h2>{heading}</h2>
        {picture && <img className="scm-form-pic" src={picture} alt="" />}
        <p className="sub">{t('scm.form.privacy')}</p>
        <label className="vh-label">
          {t('scm.form.title')}
          <input className="vh-input" value={title} maxLength={TITLE_MAX} required autoFocus placeholder={t('scm.form.titlePh')} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="vh-label">
          {t('scm.form.desc')}
          <textarea className="vh-input scm-textarea" value={desc} maxLength={DESC_MAX} rows={3} placeholder={t('scm.form.descPh')} onChange={(e) => setDesc(e.target.value)} />
        </label>
        <div className="scm-form-row">
          <label className="vh-label">
            {t('scm.form.order')}
            <input className="vh-input" type="number" min={0} max={ORDER_MAX} step={1} value={order} onChange={(e) => setOrder(e.target.value)} />
            <span className="sub">{t('scm.form.orderHelp')}</span>
          </label>
          <label className="scm-check">
            <input type="checkbox" checked={visible} onChange={(e) => setVisible(e.target.checked)} />
            {t('scm.form.visible')}
          </label>
        </div>
        {err && <p className="lg-error" role="alert">{err}</p>}
        <div className="scm-actions">
          <button type="button" className="btn ghost sm" onClick={onClose} disabled={busy}>{t('scm.form.cancel')}</button>
          <button type="submit" className="btn sm acc" disabled={!ok || busy}>{busy ? t('scm.working') : submit}</button>
        </div>
      </form>
    </dialog>
  )
}
