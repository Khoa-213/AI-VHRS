import { openAuth } from '../../store/authDialog'
import {
  Check, CheckCircle, ClockCounterClockwise, NotePencil, PenNib, PencilSimple, Plus, SignOut, SlidersHorizontal, SquaresFour, Truck, User as UserIcon, WarningCircle,
} from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import PhoneVerify from '../../components/account/PhoneVerify'
import CustomerFrame from '../../components/layout/CustomerFrame'
import SkipLink from '../../components/ui/SkipLink'
import WorkspaceHeader from '../../components/ws/WorkspaceHeader'
import { ORDER_HREF } from '../../constants'
import { GROUPS, statusesOf, type StatusGroup } from '../../constants/orderStatus'
import { useAsync } from '../../hooks/useAsync'
import { LANGS, setLang, useLang, useT } from '../../i18n'
import { Link, navigate, useSearch } from '../../router/router'
import { SENT, listOrders, orderErrorKey, type Order, errText } from '../../services/orders'
import { setTheme, useTheme } from '../../store/theme'
import { authErrorKey } from '../../services/api'
import { PHONE_RULE, cleanPhone } from '../../services/auth'
import {
  saveAccount, signOut, updateProfile, useProfile, useUser,
} from '../../store/store'
import { shrinkImage } from '../../utils/shrinkImage'
import DraftsSection from './DraftsSection'
import StylesSection from './StylesSection'
import TrackingSection, { TRACKED } from './TrackingSection'
import OrderRow from './OrderRow'
import '../create-order/co-home.css'
import './account.css'

/** How many sent orders each state group holds. */
type GroupCounts = Record<StatusGroup, number>

export type Section = 'overview' | 'profile' | 'preferences' | 'orders' | 'tracking' | 'drafts' | 'styles'
const CUSTOMER_ONLY: Section[] = ['overview', 'orders', 'tracking', 'drafts', 'styles']

/** Same shell as the homepage: floating navbar, one rounded surface, framed footer. */
function Frame({ children, narrow = false }: { children: React.ReactNode; narrow?: boolean }) {
  return (
    <CustomerFrame label="Account" className="ac-frame" narrow={narrow}>{children}</CustomerFrame>
  )
}

/**
 * Every role but the customer keeps the top bar of its workspace on the account page (no sidebar, the account has its own
 * navigation), so the header does not change when they open their profile. Customers keep the site frame.
 */
function AccountFrame({ children }: { children: React.ReactNode }) {
  const user = useUser()
  if (!user || user.role === 'customer') return <Frame>{children}</Frame>
  return (
    <div className="ws ws-staff ws-account">
      <SkipLink />
      <WorkspaceHeader />
      <div className="app2">
        {/* `co-root` brings the account's own buttons and fields (scoped to the site frame) into the workspace. */}
        <main className="main2 co-root ac-ws" id="main">{children}</main>
      </div>
    </div>
  )
}

export default function Account({ section }: { section: Section }) {
  const t = useT()
  const user = useUser()
  const profile = useProfile()
  const customerUser = user?.role === 'customer'
  const counts = useAsync(
    async () => (customerUser
      ? await (async () => {
        const [orders, tracking, drafts] = await Promise.all([SENT, TRACKED, 'DRAFT' as const].map((status) => listOrders({ status, pageSize: 1 })))
        return { orders: orders.total, tracking: tracking.total, drafts: drafts.total }
      })()
      : null),
    [user?.id, customerUser, section],
  )

  if (!user) {
    return (
      <Frame narrow>
        <div className="co-card co-card--msg">
          <h1 className="co-h1">{t('acct.guestTitle')}</h1>
          <p className="co-lede">{t('acct.guestBody')}</p>
          <button className="co-btn co-btn--solid" onClick={() => openAuth('login', '/account')}>{t('nav.signIn')}</button>
        </div>
      </Frame>
    )
  }

  const customer = user.role === 'customer'
  const current: Section = !customer && CUSTOMER_ONLY.includes(section) ? 'profile' : section
  const firstName = (profile.fullName || user.name).trim().split(/\s+/).slice(-1)[0] ?? ''
  const shownName = profile.fullName || user.name
  const initial = shownName.trim().charAt(0).toUpperCase()

  const item = (id: Section, to: string, label: string, icon: React.ReactNode, count?: number) => (
    <Link key={id} to={to} className={`ac-nav-item${current === id ? ' on' : ''}`} aria-current={current === id ? 'page' : undefined}>
      {icon}
      <span>{label}</span>
      {!!count && <b className="vh-mono">{count}</b>}
    </Link>
  )

  return (
    <AccountFrame>
      <div className="ac">
        <header className="ac-head">
          {profile.avatar
            ? <img src={profile.avatar} alt="" className="ac-avatar" />
            : <span className="ac-avatar ac-avatar--initial">{initial}</span>}
          <div className="ac-head-text">
            <h1 className="co-h1 ac-h1">{customer && current === 'overview' ? t('acct.ov.hello', { name: firstName }) : shownName}</h1>
            <p>{user.email || t('acct.sub')}</p>
          </div>
          {customer && (
            <Link to={ORDER_HREF} className="co-btn co-btn--solid ac-new">
              <Plus size={18} aria-hidden />
              {t('acct.ov.newOrder')}
            </Link>
          )}
        </header>

        <div className="ac-grid">
          <nav className="ac-nav" aria-label={t('acct.navAria')}>
            {customer && item('overview', '/account', t('acct.nav.overview'), <SquaresFour size={20} aria-hidden />)}
            {customer && (
              <>
                <span className="ac-nav-group">{t('acct.group.orders')}</span>
                {item('orders', '/account/orders', t('acct.nav.orders'), <ClockCounterClockwise size={20} aria-hidden />, counts.data?.orders)}
                {item('tracking', '/account/tracking', t('acct.nav.tracking'), <Truck size={20} aria-hidden />, counts.data?.tracking)}
                {item('drafts', '/account/drafts', t('acct.nav.drafts'), <NotePencil size={20} aria-hidden />, counts.data?.drafts)}
                {item('styles', '/account/styles', t('acct.nav.styles'), <PenNib size={20} aria-hidden />)}
              </>
            )}
            <span className="ac-nav-group">{t('acct.group.settings')}</span>
            {item('profile', customer ? '/account/profile' : '/account', t('acct.nav.profile'), <UserIcon size={20} aria-hidden />)}
            {item('preferences', '/account/preferences', t('acct.nav.preferences'), <SlidersHorizontal size={20} aria-hidden />)}
            <button type="button" className="ac-nav-item ac-nav-out" onClick={() => { signOut(); navigate('/') }}>
              <SignOut size={20} aria-hidden />
              <span>{t('acct.signOut')}</span>
            </button>
          </nav>

          <section className="ac-body" aria-live="polite">
            {current === 'overview' && <OverviewSection counts={counts.data} />}
            {current === 'profile' && <ProfileSection />}
            {current === 'preferences' && <PreferencesSection />}
            {current === 'orders' && <OrdersSection />}
            {current === 'tracking' && <TrackingSection />}
            {current === 'styles' && <StylesSection />}
            {current === 'drafts' && (
              <>
                <h2 className="ac-h2">{t('acct.d.title')}</h2>
                <DraftsSection />
              </>
            )}
          </section>
        </div>
      </div>
    </AccountFrame>
  )
}

/** The landing page of the account: a board of the states (what waits for the customer, what the workshop is doing, what
 *  is done, what is not sent yet), then what waits for the customer, the drafts and the latest orders. */
function OverviewSection({ counts }: { counts: { orders: number; drafts: number } | null | undefined }) {
  const t = useT()
  const user = useUser()
  const board = useAsync(async () => {
    const [action, workshop, done] = await Promise.all((['action', 'workshop', 'done'] as const).map((g) => listOrders({ status: statusesOf(g), pageSize: 1 })))
    return { action: action.total, workshop: workshop.total, done: done.total }
  }, [])
  const waiting = useAsync(() => listOrders({ status: statusesOf('action'), pageSize: 3 }), [])
  // the latest of the rest: what waits for the customer is already listed above
  const recent = useAsync(() => listOrders({ status: SENT.filter((x) => !statusesOf('action').includes(x)), pageSize: 3 }), [])
  const drafts = useAsync(() => listOrders({ status: 'DRAFT', pageSize: 2 }), [])
  const mine: Order[] = waiting.data?.items ?? []
  const orders: Order[] = recent.data?.items ?? []
  const open: Order[] = drafts.data?.items ?? []
  const moreWaiting = (board.data?.action ?? 0) > mine.length
  const tiles: { id: StatusGroup | 'draft'; n: number | undefined; to: string; label: string }[] = [
    { id: 'action', n: board.data?.action, to: '/account/orders?g=action', label: t('acct.g.action') },
    { id: 'workshop', n: board.data?.workshop, to: '/account/orders?g=workshop', label: t('acct.g.workshop') },
    { id: 'done', n: board.data?.done, to: '/account/orders?g=done', label: t('acct.g.done') },
    { id: 'draft', n: counts?.drafts, to: '/account/drafts', label: t('acct.ov.drafts') },
  ]
  return (
    <>
      {!user?.phone && (
        <div className="ac-tip" role="status">
          <span>{t('acct.ov.addPhone')}</span>
          <Link to="/account/profile" className="vh-link">{t('acct.ov.addPhoneCta')}</Link>
        </div>
      )}

      <ul className="ac-board">
        {tiles.map((x, i) => (
          <li key={x.id} style={{ '--i': i } as React.CSSProperties}>
            <Link to={x.to} className={`ac-stat ac-stat--${x.id}${x.n ? ' has' : ''}`}>
              <span className="ac-stat-n">{x.n ?? '–'}</span>
              <span className="ac-stat-k"><i aria-hidden="true" />{x.label}</span>
            </Link>
          </li>
        ))}
      </ul>

      <div className="ac-block">
        <div className="ac-h2-row">
          <h2 className="ac-h3">{t('acct.ov.needYou')}</h2>
          {moreWaiting && <Link to="/account/orders?g=action" className="vh-link">{t('acct.ov.viewAll')}</Link>}
        </div>
        {mine.length ? (
          <ul className="ac-orders">{mine.map((o) => <li key={o.id}><OrderRow order={o} /></li>)}</ul>
        ) : (
          !waiting.loading && <p className="ac-clear">{t('acct.ov.allClear')}</p>
        )}
      </div>

      <div className="ac-block">
        <div className="ac-h2-row">
          <h2 className="ac-h3">{t('acct.ov.draftsTitle')}</h2>
          {open.length > 0 && <Link to="/account/drafts" className="vh-link">{t('acct.ov.viewAll')}</Link>}
        </div>
        {open.length ? (
          <ul className="ac-orders">{open.map((d) => <li key={d.id}><OrderRow order={d} /></li>)}</ul>
        ) : (
          !drafts.loading && <p className="ac-muted">{t('acct.ov.noDrafts')}</p>
        )}
      </div>

      <div className="ac-block">
        <div className="ac-h2-row">
          <h2 className="ac-h3">{t('acct.ov.recent')}</h2>
          {orders.length > 0 && <Link to="/account/orders" className="vh-link">{t('acct.ov.viewAll')}</Link>}
        </div>
        {orders.length ? (
          <ul className="ac-orders">{orders.map((o) => <li key={o.id}><OrderRow order={o} /></li>)}</ul>
        ) : (
          !recent.loading && (
            <div className="ac-empty">
              <b>{t('acct.o.emptyTitle')}</b>
              <span>{t('acct.o.emptyBody')}</span>
              <Link to={ORDER_HREF} className="co-btn co-btn--solid co-btn--sm">{t('acct.ov.newOrder')}</Link>
            </div>
          )
        )}
      </div>
    </>
  )
}

function ProfileSection() {
  const t = useT()
  const user = useUser()
  const profile = useProfile()
  const [form, setForm] = useState({ fullName: profile.fullName, email: profile.email, phone: profile.phone, address: profile.address, bio: profile.bio })
  const [baseline, setBaseline] = useState(form)
  // The profile is locked (fields disabled and dimmed, so they cannot be clicked into) until "Edit profile" is pressed;
  // "Cancel" puts back what was saved. The email is never editable here.
  const [editing, setEditing] = useState(false)
  const [verifying, setVerifying] = useState(false)
  // The account can arrive or change after this section opened (session check, phone verified, another tab): while nothing
  // is being edited the fields follow it, so they never show an older name or number.
  const { fullName, email, phone, address, bio } = profile
  useEffect(() => {
    if (editing) return
    const next = { fullName, email, phone, address, bio }
    setForm(next)
    setBaseline(next)
  }, [editing, fullName, email, phone, address, bio])
  const [verified, setVerified] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const file = useRef<HTMLInputElement>(null)

  const set = (patch: Partial<typeof form>) => {
    setForm((f) => ({ ...f, ...patch }))
    setSaved(false)
  }
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState('')
  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    if (saving || !editing) return
    const phone = cleanPhone(form.phone)
    if (phone && !PHONE_RULE.test(phone)) {
      setFormError(t('reg.errPhone'))
      return
    }
    setFormError('')
    setSaving(true)
    try {
      // Name and phone live on the backend account; address and bio stay on this device.
      const fullName = form.fullName.trim() || user?.name || ''
      if (fullName !== user?.name || phone !== (user?.phone ?? '')) await saveAccount({ fullName, phone: phone || null })
      updateProfile({ address: form.address, bio: form.bio })
      setBaseline({ ...form, fullName, phone: phone || '' })
      setForm((f) => ({ ...f, fullName, phone: phone || '' }))
      setSaved(true)
      setVerified(false)
      setEditing(false)
    } catch (err) {
      setFormError(t(authErrorKey(err)))
    } finally {
      setSaving(false)
    }
  }
  const startEdit = () => {
    setEditing(true)
    setVerifying(false)
    setSaved(false)
    setFormError('')
  }
  const cancelEdit = () => {
    setForm(baseline)
    setEditing(false)
    setFormError('')
  }
  const pick = async (f: File | undefined) => {
    if (!f) return
    setError('')
    try {
      updateProfile({ avatar: await shrinkImage(f, 360, 0.82) })
    } catch {
      setError(t('acct.p.photoErr'))
    }
  }

  const dirty = (Object.keys(form) as (keyof typeof form)[]).some((k) => form[k] !== baseline[k])
  const locked = !editing
  // The verification is about the number saved on the account, not about what is being typed.
  const accountPhone = user?.phone ?? ''
  const phoneVerified = !!user?.phoneVerified

  return (
    <>
      <h2 className="ac-h2">{t('acct.p.title')}</h2>

      <div className="ac-photo">
        {profile.avatar
          ? <img src={profile.avatar} alt="" className="ac-avatar ac-avatar--lg" />
          : <span className="ac-avatar ac-avatar--lg ac-avatar--initial">{(profile.fullName || user?.name || '').trim().charAt(0).toUpperCase()}</span>}
        <div className="ac-photo-text">
          <span className="ac-label">{t('acct.p.picture')}</span>
          <div className="ac-photo-actions">
            <button type="button" className="co-btn co-btn--line co-btn--sm" onClick={() => file.current?.click()}>{t('acct.p.edit')}</button>
            {profile.avatar && (
              <button type="button" className="vh-link" onClick={() => updateProfile({ avatar: null })}>{t('acct.p.remove')}</button>
            )}
          </div>
          {error && <span className="ac-error" role="alert">{error}</span>}
        </div>
        <input
          ref={file}
          type="file"
          accept="image/*"
          hidden
          onChange={(e) => {
            void pick(e.target.files?.[0])
            e.target.value = ''
          }}
        />
        {/* On the row of the photo, at the right end (under "New order"); Save and Cancel take over under the form. */}
        {!editing && (
          <button type="button" className="co-btn co-btn--solid co-btn--sm ac-edit-profile" onClick={startEdit}><PencilSimple size={18} aria-hidden />{t('acct.p.editProfile')}</button>
        )}
      </div>

      <form className={`ac-form${locked ? ' ac-form--locked' : ''}`} onSubmit={save}>
        <fieldset className="ac-group">
          <legend>{t('acct.p.sec.contact')}</legend>
          <label className="ac-field">
            <span>{t('acct.p.name')}</span>
            <input className="vh-input" autoComplete="name" value={form.fullName} disabled={locked} onChange={(e) => set({ fullName: e.target.value })} />
            <small>{t('acct.p.nameHelp')}</small>
          </label>
          <div className="ac-field">
            <label htmlFor="ac-phone">{t('acct.p.phone')}</label>
            <input id="ac-phone" className="vh-input" inputMode="tel" autoComplete="tel" value={form.phone} disabled={locked}
              aria-describedby="ac-phone-help" onChange={(e) => set({ phone: e.target.value })} />
            {accountPhone && (
              <div className="ac-phone-state">
                {phoneVerified ? (
                  <span className="ac-chip ac-chip--ok"><CheckCircle size={16} weight="fill" aria-hidden />{t('ph.verified')}</span>
                ) : (
                  <>
                    <span className="ac-chip ac-chip--warn"><WarningCircle size={16} weight="fill" aria-hidden />{t('ph.unverified')}</span>
                    {!verifying && (
                      <button type="button" className="co-btn co-btn--line co-btn--sm ac-verify" disabled={editing} onClick={() => { setVerifying(true); setVerified(false) }}>{t('ph.verify')}</button>
                    )}
                  </>
                )}
                {verified && phoneVerified && <span className="ac-fine" role="status">{t('ph.done')}</span>}
              </div>
            )}
            <small id="ac-phone-help">
              {accountPhone && !phoneVerified ? t(editing ? 'ph.saveFirst' : 'ph.why') : t('acct.p.phoneHelp')}
            </small>
            {verifying && accountPhone && !phoneVerified && !editing && (
              <PhoneVerify look="page" autoSend cancelLabel={t('acct.p.cancel')} onCancel={() => setVerifying(false)}
                onVerified={() => { setVerifying(false); setVerified(true) }} />
            )}
          </div>
          <label className="ac-field">
            <span>{t('acct.p.email')}</span>
            <input className="vh-input" type="email" autoComplete="email" value={form.email} disabled />
            <small>{t('acct.p.emailLocked')}</small>
          </label>
        </fieldset>

        <fieldset className="ac-group">
          <legend>{t('acct.p.sec.delivery')}</legend>
          <label className="ac-field">
            <span>{t('acct.p.address')}</span>
            <input className="vh-input" autoComplete="street-address" value={form.address} disabled={locked} onChange={(e) => set({ address: e.target.value })} />
            <small>{t('acct.p.addressHelp')}</small>
          </label>
        </fieldset>

        <fieldset className="ac-group">
          <legend>{t('acct.p.sec.about')}</legend>
          <label className="ac-field">
            <span>{t('acct.p.bio')}</span>
            <textarea className="vh-textarea" rows={3} placeholder={locked ? undefined : t('acct.p.bioPh')} value={form.bio} disabled={locked} onChange={(e) => set({ bio: e.target.value })} />
          </label>
        </fieldset>

        <div className="ac-actions">
          {editing ? (
            <>
              <button type="submit" className="co-btn co-btn--solid" disabled={saving || !dirty}>{t(saving ? 'acct.p.saving' : 'acct.p.save')}</button>
              <button type="button" className="co-btn co-btn--line" disabled={saving} onClick={cancelEdit}>{t('acct.p.cancel')}</button>
              {dirty && !saving && <span className="ac-unsaved">{t('acct.p.unsaved')}</span>}
            </>
          ) : (
            <>
              {saved && <span className="ac-saved" role="status"><Check size={16} weight="bold" aria-hidden />{t('acct.p.saved')}</span>}
            </>
          )}
          {formError && <span className="ac-error" role="alert">{formError}</span>}
        </div>
      </form>
    </>
  )
}

function PreferencesSection() {
  const t = useT()
  const theme = useTheme()
  const lang = useLang()
  return (
    <>
      <h2 className="ac-h2">{t('acct.pf.title')}</h2>
      <div className="ac-pref">
        <div className="ac-pref-text">
          <b>{t('acct.pf.theme')}</b>
          <span>{t('acct.pf.themeHelp')}</span>
        </div>
        <div className="ac-seg" role="radiogroup" aria-label={t('acct.pf.theme')}>
          {(['light', 'dark'] as const).map((m) => (
            <button key={m} role="radio" aria-checked={theme === m} className={theme === m ? 'on' : ''} onClick={() => setTheme(m)}>
              {t(m === 'light' ? 'acct.pf.light' : 'acct.pf.dark')}
            </button>
          ))}
        </div>
      </div>
      <div className="ac-pref">
        <div className="ac-pref-text">
          <b>{t('acct.pf.language')}</b>
          <span>{t('acct.pf.languageHelp')}</span>
        </div>
        <div className="ac-seg" role="radiogroup" aria-label={t('acct.pf.language')}>
          {LANGS.map((l) => (
            <button key={l.id} role="radio" aria-checked={lang === l.id} lang={l.id} className={lang === l.id ? 'on' : ''} onClick={() => setLang(l.id)}>
              {l.name}
            </button>
          ))}
        </div>
      </div>
    </>
  )
}

/** Sent orders, split by who has the next move (`?g=action|workshop|done|closed`, none = all). */
function OrdersSection() {
  const t = useT()
  const search = useSearch()
  const asked = new URLSearchParams(search).get('g') as StatusGroup | null
  const group = asked && GROUPS.includes(asked) ? asked : null
  const [page, setPage] = useState(1)
  const [shownGroup, setShownGroup] = useState(group)
  if (shownGroup !== group) { setShownGroup(group); setPage(1) }
  const counts = useAsync(async () => {
    const pages = await Promise.all(GROUPS.map((g) => listOrders({ status: statusesOf(g), pageSize: 1 })))
    const out: GroupCounts = { action: 0, workshop: 0, done: 0, closed: 0 }
    GROUPS.forEach((g, i) => { out[g] = pages[i].total })
    return out
  }, [])
  const list = useAsync(() => listOrders({ status: group ? statusesOf(group) : SENT, page, pageSize: 10 }), [page, group])
  const orders: Order[] = list.data?.items ?? []
  const total = list.data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / 10))
  const all = counts.data ? GROUPS.reduce((n, g) => n + counts.data![g], 0) : undefined
  const tabs: { id: StatusGroup | null; n: number | undefined }[] = [{ id: null, n: all }, ...GROUPS.map((g) => ({ id: g, n: counts.data?.[g] }))]
  return (
    <>
      <div className="ac-h2-row">
        <h2 className="ac-h2">{t('acct.o.title')}</h2>
        {total > 0 && <span className="vh-mono ac-count">{t('acct.o.count', { n: total })}</span>}
      </div>
      <nav className="ac-tabs" aria-label={t('acct.g.filter')}>
        {tabs.map((x) => (
          <Link key={x.id ?? 'all'} to={x.id ? `/account/orders?g=${x.id}` : '/account/orders'} className={`ac-tab ac-tab--${x.id ?? 'all'}${group === x.id ? ' on' : ''}`} aria-current={group === x.id ? 'page' : undefined}>
            {t(`acct.g.${x.id ?? 'all'}`)}
            {x.n !== undefined && <span className="vh-mono">{x.n}</span>}
          </Link>
        ))}
      </nav>
      {list.loading && !list.data && <p className="vh-lede" role="status">{t('co.loading')}</p>}
      {!!list.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(list.error))}</p>}
      {orders.length ? (
        <ul className="ac-orders">{orders.map((o) => <li key={o.id}><OrderRow order={o} showTotal /></li>)}</ul>
      ) : (
        !list.loading && (
          <div className="ac-empty">
            <b>{group ? t('acct.o.emptyGroup') : t('acct.o.emptyTitle')}</b>
            {!group && <span>{t('acct.o.emptyBody')}</span>}
          </div>
        )
      )}
      {pages > 1 && (
        <div className="ac-pager">
          <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t('acct.o.prev')}</button>
          <span className="vh-mono">{page} / {pages}</span>
          <button className="vh-btn vh-btn--ghost vh-btn--sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t('acct.o.next')}</button>
        </div>
      )}
    </>
  )
}
