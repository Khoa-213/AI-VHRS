import AdminSelect from '../../components/admin/AdminSelect'
import { UserCirclePlus } from '@phosphor-icons/react'
import { useMemo, useState } from 'react'
import AdminFrame from '../../components/admin/AdminFrame'
import { Card, Chip, type Tone } from '../../components/admin/AdminViz'
import { useAsync } from '../../hooks/useAsync'
import { useDebounced } from '../../hooks/useDebounced'
import { useLocale, useT } from '../../i18n'
import {
  INTERNAL_ROLES, ROLES, STATUSES, accountSessions, allAccounts, createAccount, revokeSessions, sendPasswordReset, setAccountPassword,
  unlockLogin, updateAccount, type AccountSession, type AccountStatus, type AccountTool, type AdminAccount,
} from '../../services/admin'
import { PASSWORD_RULE, PHONE_RULE, cleanPhone } from '../../services/auth'
import { ApiError } from '../../services/api'
import { errDetails, errText, orderErrorKey } from '../../services/orders'
import { useUser } from '../../store/store'

const PAGE_SIZE = 12
const EMAIL = /^\S+@\S+\.\S+$/
const STATUS_TONE: Record<AccountStatus, Tone> = { ACTIVE: 'good', LOCKED: 'warn', DISABLED: 'mute' }
/** Accounts whose name, phone and password the Admin looks after (the Admin created them). */
const STAFF_ROLES = ['STAFF', 'TECHNICAL_STAFF', 'MANAGER']
const REASON_MIN = 10        // backend: setting someone's password needs a reason of 10 characters or more
/** Codes of the reset e-mail that the shared error table words for other screens. */
const RESET_MAIL_ERRORS: Record<string, string> = { OTP_RESEND_TOO_SOON: 'err.resetMailWait', OTP_DAILY_LIMIT: 'err.resetMailLimit' }

const initialParams = () => {
  const p = new URLSearchParams(window.location.search)
  const s = p.get('status')
  return { creating: p.get('new') === '1', status: STATUSES.find((x) => x === s) ?? '', q: p.get('q') ?? '' }
}

/**
 * Admin only. One list, one search box and two filters. Each person has a single "Manage" button that opens what can be changed
 * (status, role). New internal accounts are added from the button at the top (customers register themselves, BR-01).
 */
export default function Accounts() {
  const t = useT()
  const me = useUser()
  const start = useMemo(initialParams, [])
  const [q, setQ] = useState(start.q)
  const [role, setRole] = useState('')
  const [status, setStatus] = useState<string>(start.status)
  const [page, setPage] = useState(1)
  const search = useDebounced(q, 350)
  const [open, setOpen] = useState<number | null>(null)
  const [creating, setCreating] = useState(start.creating)
  const [notice, setNotice] = useState('')
  /** Only the accounts that wrong passwords locked for a while (not the LOCKED status). */
  const [onlyLocked, setOnlyLocked] = useState(false)

  // Every match is loaded and paged here (the backend pages oldest first); the role filter is applied here too.
  const list = useAsync(() => allAccounts({ q: search, status, loginLocked: onlyLocked }), [search, status, onlyLocked])
  const all = (list.data ?? []).filter((a) => !role || a.role === role)
  const pages = Math.max(1, Math.ceil(all.length / PAGE_SIZE))
  const shown = all.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)

  const done = (msg: string) => {
    setNotice(msg)
    setOpen(null)
    setCreating(false)
    void list.reload()
  }

  return (
    <AdminFrame
      active="accounts"
      title={t('ad.acc.title')}
      actions={!creating && (
        <button type="button" className="adm-btn adm-btn--solid" onClick={() => { setCreating(true); setNotice('') }}>
          <UserCirclePlus size={20} aria-hidden />{t('adm.acc.add')}
        </button>
      )}
    >
      {creating && (
        <Card title={t('adm.acc.add')} sub={t('adm.acc.addHint')}>
          <CreateForm onDone={() => done(t('adm.acc.createdNext'))} onCancel={() => setCreating(false)} />
        </Card>
      )}

      <Card title={t('ad.acc.title')} sub={t('ad.acc.count', { n: all.length })}>
        <div className="adm-toolbar">
          <input className="adm-input adm-toolbar-search" type="search" aria-label={t('ad.acc.search')} value={q} placeholder={t('ad.acc.searchPh')} onChange={(e) => { setQ(e.target.value); setPage(1) }} />
          <AdminSelect label={t('ad.acc.role')} value={role} onChange={(value) => { setRole(value); setPage(1) }} options={[{ value: '', label: t('ad.acc.allRoles') }, ...ROLES.map((r) => ({ value: r, label: t(`ad.role.${r}`) }))]} />
          <AdminSelect label={t('ad.acc.status')} value={status} onChange={(value) => { setStatus(value); setPage(1) }} options={[{ value: '', label: t('ad.acc.allStatus') }, ...STATUSES.map((r) => ({ value: r, label: t(`ad.status.${r}`) }))]} />
          <label className="adm-check">
            <input type="checkbox" checked={onlyLocked} onChange={(e) => { setOnlyLocked(e.target.checked); setPage(1) }} />
            <span>{t('adm.acc.onlyLocked')}</span>
          </label>
        </div>

        {notice && <p className="adm-note" role="status">{notice}</p>}
        {!!list.error && <p className="adm-error" role="alert">{errText(t, orderErrorKey(list.error))}</p>}
        {list.loading && !list.data && <p className="adm-fine" role="status">{t('co.loading')}</p>}

        <div className="adm-people">
          {shown.map((a) => (
            <Person key={a.id} a={a} self={a.id === me?.id} open={open === a.id} onToggle={() => setOpen(open === a.id ? null : a.id)} onDone={() => done(t('ad.acc.saved'))}
              onReload={(msg) => { if (msg) setNotice(msg); void list.reload() }} />
          ))}
          {list.data && !shown.length && <p className="adm-fine">{t('adm.acc.emptyBody')}</p>}
        </div>

        {list.data && all.length > PAGE_SIZE && (
          <div className="adm-pager">
            <span />
            <div>
              <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t('ad.prev')}</button>
              <span>{t('ad.page', { page, pages })}</span>
              <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t('ad.next')}</button>
            </div>
          </div>
        )}
      </Card>
    </AdminFrame>
  )
}

const initial = (name: string) => name.trim().charAt(0).toUpperCase() || '?'

/** The list is read again after a tool changed the account; with a message, it is shown above the list. */
type Reload = (msg?: string) => void

function Person({ a, self, open, onToggle, onDone, onReload }: { a: AdminAccount; self: boolean; open: boolean; onToggle: () => void; onDone: () => void; onReload: Reload }) {
  const t = useT()
  const locale = useLocale()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  // Wrong passwords locked signing in for a while. One click lifts it: nothing is lost by it, and the person is waiting.
  const unlock = async () => {
    setBusy(true); setErr('')
    try {
      await unlockLogin(a.id)
      onReload(t('adm.acc.unlocked', { name: a.name }))
    } catch (e) {
      setErr(orderErrorKey(e))
      onReload()
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className={`adm-person${a.status === 'ACTIVE' ? '' : ' off'}`}>
      <div className="adm-person-main">
        <div className="adm-who">
          <span className="adm-avatar" aria-hidden>{initial(a.name)}</span>
          <div className="adm-who-text">
            <b>{a.name}{self ? ` (${t('ad.acc.you')})` : ''}</b>
            <span>{a.email}</span>
          </div>
        </div>
        <div className="adm-person-meta">
          <span>{t(`ad.role.${a.role}`)}</span>
          <Chip tone={STATUS_TONE[a.status] ?? 'mute'}>{t(`ad.status.${a.status}`)}</Chip>
          {a.loginLockedUntil && <Chip tone="warn">{t('adm.acc.tempLocked', { when: new Date(a.loginLockedUntil).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' }) })}</Chip>}
        </div>
        <div className="adm-person-act">
          {a.loginLockedUntil && !self && (
            <button type="button" className="adm-btn adm-btn--solid adm-btn--sm" disabled={busy} onClick={() => void unlock()}>{t('adm.acc.unlockLogin')}</button>
          )}
          <button type="button" className="adm-btn adm-btn--line adm-btn--sm" aria-expanded={open} onClick={onToggle}>{open ? t('ov.back') : t('adm.acc.edit')}</button>
        </div>
      </div>
      {err && <p className="adm-error" role="alert">{errText(t, err)}</p>}
      {open && <EditForm a={a} self={self} onDone={onDone} />}
      {open && !self && <SignIn a={a} onReload={onReload} />}
    </div>
  )
}

/**
 * The sign-in of one account: the devices signed in now (and signing them all out), the reset e-mail, and a new password
 * for an internal account. Another Admin's account only gets the reset e-mail: the rest of an Admin account is not changed
 * from here. Setting a password asks for the Admin's own password and a reason, like the switches about money.
 */
function SignIn({ a, onReload }: { a: AdminAccount; onReload: Reload }) {
  const t = useT()
  const locale = useLocale()
  const [sessions, setSessions] = useState<AccountSession[] | null>(null)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [note, setNote] = useState('')
  const [form, setForm] = useState<{ next: string; reason: string; mine: string } | null>(null)
  const managed = a.role !== 'ADMIN'                    // an Admin account is not changed by another Admin
  const staff = STAFF_ROLES.includes(a.role)
  const when = (iso: string) => new Date(iso).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })

  const run = async (name: string, job: AccountTool) => {
    setBusy(name); setErr(''); setNote('')
    try {
      setNote(await job())
      onReload()
    } catch (e) {
      const code = e instanceof ApiError ? e.code : ''
      setErr(RESET_MAIL_ERRORS[code] ?? orderErrorKey(e))
    } finally {
      setBusy('')
    }
  }
  const showSessions = () => run('list', async () => { setSessions(await accountSessions(a.id)); return '' })
  const signOut = () => {
    if (!window.confirm(t('adm.sec.signOutAsk', { name: a.name }))) return
    void run('out', async () => { const n = await revokeSessions(a.id); setSessions(null); return t('adm.sec.signedOut', { n }) })
  }
  const mail = () => run('mail', async () => { await sendPasswordReset(a.id); return t('adm.sec.mailSent', { email: a.email }) })
  const setPassword = () => {
    if (!form) return
    void run('password', async () => { await setAccountPassword(a.id, form.next, form.mine, form.reason); setForm(null); setSessions(null); return t('adm.sec.passwordSet') })
  }
  const formOk = !!form && PASSWORD_RULE.test(form.next) && form.reason.trim().length >= REASON_MIN && !!form.mine

  return (
    <div className="adm-edit" data-signin={a.id}>
      <p className="adm-fine">
        <b>{t('adm.sec.title')}</b>{' · '}{t('adm.sec.sessions', { n: a.activeSessions })}
        {a.failedLoginCount > 0 && <>{' · '}{t('adm.sec.failed', { n: a.failedLoginCount })}</>}
        {a.lastLoginAt && <>{' · '}{t('adm.sec.lastLogin', { when: when(a.lastLoginAt) })}</>}
      </p>
      <div className="adm-actions">
        <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={!!busy} onClick={() => (sessions ? setSessions(null) : void showSessions())}>{t(sessions ? 'adm.sec.hideDevices' : 'adm.sec.devices')}</button>
        {managed && <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={!!busy || a.activeSessions === 0} onClick={signOut}>{t('adm.sec.signOut')}</button>}
        <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={!!busy || a.status !== 'ACTIVE'} onClick={() => void mail()}>{t('adm.sec.mail')}</button>
        {managed && staff && !form && <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={!!busy} onClick={() => { setForm({ next: '', reason: '', mine: '' }); setErr(''); setNote('') }}>{t('adm.sec.password')}</button>}
      </div>
      {sessions && (
        <ul className="adm-list" style={{ listStyle: 'none', margin: 0, padding: 0 }}>
          {sessions.length === 0 && <li className="adm-fine">{t('adm.sec.noDevices')}</li>}
          {sessions.map((s, i) => (
            <li key={i} className="adm-item">
              <div className="adm-item-text">
                <b>{t('adm.sec.deviceSince', { when: when(s.createdAt) })}</b>
                <span className="adm-mono">{[s.ip, s.userAgent].filter(Boolean).join(' · ') || '–'}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {form && (
        <div className="adm-sconfirm" role="group" aria-label={t('adm.sec.password')}>
          <p className="adm-fine">{t('adm.sec.passwordNote', { name: a.name })}</p>
          <label className="adm-field">
            {t('adm.sec.newPassword')}
            <input type="password" autoComplete="new-password" maxLength={72} value={form.next} disabled={!!busy} onChange={(e) => setForm({ ...form, next: e.target.value })} />
            <small>{t('reg.passwordHelp')}</small>
          </label>
          <label className="adm-field">
            {t('rs.reason')}
            <input maxLength={500} value={form.reason} disabled={!!busy} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
          </label>
          <label className="adm-field">
            {t('rs.password')}
            <input type="password" autoComplete="current-password" maxLength={200} value={form.mine} disabled={!!busy} onChange={(e) => setForm({ ...form, mine: e.target.value })} />
          </label>
          <div className="adm-srow-edit">
            <button type="button" className="adm-btn adm-btn--solid adm-btn--sm" disabled={!!busy || !formOk} onClick={setPassword}>{t('rs.confirm')}</button>
            <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={!!busy} onClick={() => { setForm(null); setErr('') }}>{t('ov.back')}</button>
          </div>
        </div>
      )}
      {note && <p className="adm-note" role="status">{note}</p>}
      {err && <p className="adm-error" role="alert">{errText(t, err)}</p>}
    </div>
  )
}

function EditForm({ a, self, onDone }: { a: AdminAccount; self: boolean; onDone: () => void }) {
  const t = useT()
  const [status, setStatus] = useState<AccountStatus>(a.status)
  const [role, setRole] = useState(a.role)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  // The Admin typed the name and phone of an internal account when creating it, and corrects them here. A customer's
  // profile is the customer's own.
  const staff = STAFF_ROLES.includes(a.role)
  const [name, setName] = useState(a.name)
  const [phone, setPhone] = useState(a.phone ?? '')
  const cleanedPhone = cleanPhone(phone)
  const nameChanged = staff && name.trim() !== a.name
  const phoneChanged = staff && cleanedPhone !== (a.phone ?? '')
  const profileOk = (!nameChanged || !!name.trim()) && (!phoneChanged || !cleanedPhone || PHONE_RULE.test(cleanedPhone))
  // What the account still holds, when the backend refused the change for that (409 ACCOUNT_HAS_OPEN_WORK): ids by kind.
  const [held, setHeld] = useState<OpenWork | null>(null)
  const changed = status !== a.status || role !== a.role || nameChanged || phoneChanged

  const save = async (force = false) => {
    if (busy || !changed || !profileOk) return
    setBusy(true)
    setErr('')
    try {
      await updateAccount(a.id, {
        ...(status !== a.status ? { status } : {}),
        ...(role !== a.role ? { role } : {}),
        ...(nameChanged ? { full_name: name.trim() } : {}),
        ...(phoneChanged ? { phone: cleanedPhone || null } : {}),
        ...(reason.trim() ? { reason: reason.trim() } : {}),
        ...(force ? { force: true } : {}),
      })
      onDone()
    } catch (e) {
      if (e instanceof ApiError && e.code === 'ACCOUNT_HAS_OPEN_WORK') setHeld(openWork(e.details))
      else setErr(orderErrorKey(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="adm-edit">
      <div className="adm-formgrid">
        <fieldset className="adm-fieldset" disabled={self}>
          <legend>{t('ad.acc.status')}</legend>
          <div className="adm-seg-radio">
            {STATUSES.map((s) => (
              <label key={s}><input type="radio" name={`st-${a.id}`} checked={status === s} onChange={() => setStatus(s)} />{t(`ad.status.${s}`)}</label>
            ))}
          </div>
        </fieldset>
        <label className="adm-field">
          {t('ad.acc.role')}
          <AdminSelect label={t('ad.acc.role')} value={role} disabled={self || busy} onChange={setRole} options={ROLES.map((r) => ({ value: r, label: t(`ad.role.${r}`) }))} />
        </label>
        <label className="adm-field">
          {t('ad.acc.reason')}
          <input value={reason} maxLength={500} placeholder={t('ad.acc.reasonPh')} onChange={(e) => setReason(e.target.value)} />
        </label>
        {staff && !self && (
          <>
            <label className="adm-field">{t('ad.acc.name')}<input maxLength={150} value={name} disabled={busy} onChange={(e) => setName(e.target.value)} /></label>
            <label className="adm-field">
              {t('ad.acc.phone')}
              <input inputMode="tel" value={phone} disabled={busy} onChange={(e) => setPhone(e.target.value)} />
              {phoneChanged && <small>{t('adm.acc.phoneReverify')}</small>}
            </label>
          </>
        )}
      </div>
      {status !== a.status && <p className="adm-consequence">{t(`adm.acc.hint.${status}`)}</p>}
      {self && <p className="adm-consequence">{t('ad.acc.selfWarn')}</p>}
      {err && <p className="adm-error" role="alert">{errText(t, err)}</p>}
      {held && changed && (
        <div className="adm-consequence" role="alert">
          <p><b>{t('adm.acc.held.title')}</b></p>
          {held.orders.length > 0 && <p>{t('adm.acc.held.orders', { n: held.orders.length, list: held.orders.map((x) => `#${x}`).join(', ') })}</p>}
          {held.jobs.length > 0 && <p>{t('adm.acc.held.jobs', { n: held.jobs.length, list: held.jobs.map((x) => `#${x}`).join(', ') })}</p>}
          {held.robots.length > 0 && <p>{t('adm.acc.held.robots', { n: held.robots.length, list: held.robots.map((x) => `#${x}`).join(', ') })}</p>}
          <p>{t('adm.acc.held.help')}</p>
        </div>
      )}
      <div className="adm-actions">
        <button type="button" className="adm-btn adm-btn--solid" disabled={busy || !changed || !profileOk || self} onClick={() => void save()}>{t('ad.acc.save')}</button>
        {held && changed && (
          <button type="button" className="adm-btn adm-btn--line" disabled={busy || self || !reason.trim()} onClick={() => { if (window.confirm(t('adm.acc.held.ask', { name: a.name }))) void save(true) }}>
            {t('adm.acc.held.force')}
          </button>
        )}
      </div>
    </div>
  )
}

interface OpenWork { orders: number[]; jobs: number[]; robots: number[] }

/** `details` of 409 ACCOUNT_HAS_OPEN_WORK: only the kinds the account holds are present. */
function openWork(details: unknown): OpenWork {
  const d = (details && typeof details === 'object' ? details : {}) as Record<string, unknown>
  const ids = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is number => typeof x === 'number') : [])
  return { orders: ids(d.orders), jobs: ids(d.jobs), robots: ids(d.robots) }
}

function CreateForm({ onDone, onCancel }: { onDone: () => void; onCancel: () => void }) {
  const t = useT()
  const [f, setF] = useState({ email: '', name: '', phone: '', password: '', role: INTERNAL_ROLES[0] as string })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [lines, setLines] = useState<string[]>([])
  // The password the backend made when the Admin left it empty: shown once, here, to copy or read out.
  const [made, setMade] = useState<{ name: string; email: string; password: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const phone = cleanPhone(f.phone)
  const ok = !!f.name.trim() && EMAIL.test(f.email.trim()) && (!f.password || PASSWORD_RULE.test(f.password)) && (!phone || PHONE_RULE.test(phone))

  const submit = async () => {
    if (busy || !ok) return
    setBusy(true)
    setErr('')
    setLines([])
    try {
      const res = await createAccount({ email: f.email.trim(), full_name: f.name.trim(), role: f.role, ...(f.password ? { password: f.password } : {}), ...(phone ? { phone } : {}) })
      setF({ email: '', name: '', phone: '', password: '', role: INTERNAL_ROLES[0] })
      if (res.temporaryPassword) setMade({ name: res.account.name, email: res.account.email, password: res.temporaryPassword })
      else onDone()
    } catch (e) {
      setErr(orderErrorKey(e))
      setLines(errDetails(e, t))
    } finally {
      setBusy(false)
    }
  }

  if (made) {
    const copy = () => { void navigator.clipboard?.writeText(made.password).then(() => setCopied(true), () => setCopied(false)) }
    return (
      <div className="adm-edit adm-temp" style={{ borderTop: 'none', paddingTop: 0 }} role="status">
        <p><b>{t('adm.acc.tempTitle', { name: made.name })}</b></p>
        <p className="adm-fine">{made.email}</p>
        <div className="adm-temp-row">
          <code className="adm-temp-pass">{made.password}</code>
          <button type="button" className="adm-btn adm-btn--line adm-btn--sm" onClick={copy}>{t(copied ? 'adm.acc.tempCopied' : 'adm.acc.tempCopy')}</button>
        </div>
        <p className="adm-fine">{t('adm.acc.tempNote')}</p>
        <div className="adm-actions">
          <button className="adm-btn adm-btn--solid" type="button" onClick={() => { setMade(null); setCopied(false); onDone() }}>{t('adm.acc.tempDone')}</button>
        </div>
      </div>
    )
  }

  return (
    <form className="adm-edit" style={{ borderTop: 'none', paddingTop: 0 }} onSubmit={(e) => { e.preventDefault(); void submit() }}>
      <div className="adm-formgrid">
        <label className="adm-field">{t('ad.acc.name')}<input maxLength={150} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label className="adm-field">{t('ad.acc.email')}<input type="email" autoComplete="off" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></label>
        <label className="adm-field">
          {t('ad.acc.password')}
          <input type="password" autoComplete="new-password" maxLength={72} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
          <small>{t('adm.acc.passwordOptional')}</small>
        </label>
        <label className="adm-field">
          {t('ad.acc.role')}
          <AdminSelect label={t('ad.acc.role')} value={f.role} disabled={busy} onChange={(value) => setF({ ...f, role: value })} options={INTERNAL_ROLES.map((r) => ({ value: r, label: t(`ad.role.${r}`) }))} />
          <small>{t(`adm.acc.roleHelp.${f.role}`)}</small>
        </label>
        <label className="adm-field">{t('ad.acc.phone')}<input inputMode="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /><small>{t('adm.acc.optional')}</small></label>
      </div>
      {err && <p className="adm-error" role="alert">{errText(t, err)}{lines.length ? `: ${lines.join('; ')}` : ''}</p>}
      <div className="adm-actions">
        <button className="adm-btn adm-btn--solid" type="submit" disabled={busy || !ok}>{t('ad.acc.create')}</button>
        <button className="adm-btn adm-btn--line" type="button" disabled={busy} onClick={onCancel}>{t('ov.back')}</button>
      </div>
    </form>
  )
}
