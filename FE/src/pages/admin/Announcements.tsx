import { useState } from 'react'
import AdminFrame from '../../components/admin/AdminFrame'
import { Card, Chip } from '../../components/admin/AdminViz'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import { ANNOUNCE_ROLES, listAnnouncements, sendAnnouncement } from '../../services/admin'
import { errText, orderErrorKey } from '../../services/orders'

const TITLE_MIN = 3
const BODY_MIN = 5
const TITLE_MAX = 150
const BODY_MAX = 2000

/**
 * Admin only. One message to every active account of the chosen roles: in the app's bell, and by e-mail when ticked. It
 * reaches people outside the workshop, so the Admin types their own password again and confirms the number of recipients.
 * Below: what was announced before.
 */
export default function Announcements() {
  const t = useT()
  const locale = useLocale()
  const data = useAsync(listAnnouncements, [])
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [roles, setRoles] = useState<string[]>([])
  const [email, setEmail] = useState(false)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [notice, setNotice] = useState('')
  const audience = data.data?.audience ?? {}
  const total = roles.reduce((n, r) => n + (audience[r] ?? 0), 0)
  // The backend's own limits (`AnnouncementIn`): said under each box, and what still stops the Send button is listed
  // above it (owner 2026-12-21: the button was off with nothing saying why).
  const titleShort = title.trim().length < TITLE_MIN
  const bodyShort = body.trim().length < BODY_MIN
  const missing = [
    titleShort && t('an.need.title', { min: TITLE_MIN }),
    bodyShort && t('an.need.body', { min: BODY_MIN }),
    roles.length === 0 ? t('an.need.roles') : total === 0 && t('an.need.nobody'),
    !password && t('an.need.password'),
  ].filter((x): x is string => !!x)
  const ok = missing.length === 0
  const when = (iso: string) => new Date(iso).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
  const roleNames = (list: string[]) => list.map((r) => t(`ad.role.${r}`)).join(', ')

  const send = async () => {
    if (busy || !ok) return
    if (!window.confirm(t(email ? 'an.askMail' : 'an.ask', { n: total, roles: roleNames(roles) }))) return
    setBusy(true); setErr(''); setNotice('')
    try {
      const n = await sendAnnouncement({ title, body, roles, email, password })
      setNotice(t('an.sent', { n }))
      setTitle(''); setBody(''); setPassword(''); setEmail(false)
      await data.reload()
    } catch (e) {
      setErr(orderErrorKey(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AdminFrame active="announce" title={t('an.title')}>
      <Card title={t('an.new')} sub={t('an.lede')}>
        <form className="adm-edit" style={{ borderTop: 'none', paddingTop: 0 }} onSubmit={(e) => { e.preventDefault(); void send() }}>
          <label className="adm-field">
            {t('an.subject')}
            <input maxLength={TITLE_MAX} value={title} disabled={busy} aria-invalid={!!title && titleShort} aria-describedby="an-title-rule" onChange={(e) => setTitle(e.target.value)} />
            <span id="an-title-rule" className={`adm-rule${title && titleShort ? ' is-bad' : ''}`}>
              <span>{t('an.rule', { min: TITLE_MIN, max: TITLE_MAX })}</span><span>{t('an.used', { n: title.trim().length, max: TITLE_MAX })}</span>
            </span>
          </label>
          <label className="adm-field">
            {t('an.body')}
            <textarea rows={4} maxLength={BODY_MAX} value={body} disabled={busy} aria-invalid={!!body && bodyShort} aria-describedby="an-body-rule" style={{ minHeight: 110, padding: '12px 14px' }} onChange={(e) => setBody(e.target.value)} />
            <span id="an-body-rule" className={`adm-rule${body && bodyShort ? ' is-bad' : ''}`}>
              <span>{t('an.rule', { min: BODY_MIN, max: BODY_MAX })}</span><span>{t('an.used', { n: body.trim().length, max: BODY_MAX })}</span>
            </span>
          </label>
          <fieldset className="adm-fieldset" disabled={busy}>
            <legend>{t('an.to')}</legend>
            <div className="adm-checks">
              {ANNOUNCE_ROLES.map((r) => (
                <label key={r} className="adm-check">
                  <input type="checkbox" checked={roles.includes(r)} onChange={(e) => setRoles(e.target.checked ? [...roles, r] : roles.filter((x) => x !== r))} />
                  <span>{t('an.role', { role: t(`ad.role.${r}`), n: audience[r] ?? 0 })}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="adm-check">
            <input type="checkbox" checked={email} disabled={busy} onChange={(e) => setEmail(e.target.checked)} />
            <span>{t('an.email')}</span>
          </label>
          <label className="adm-field" style={{ maxWidth: 320 }}>
            {t('rs.password')}
            <input type="password" autoComplete="current-password" maxLength={200} value={password} disabled={busy} onChange={(e) => setPassword(e.target.value)} />
          </label>
          {roles.length > 0 && <p className="adm-fine" role="status">{t('an.count', { n: total })}</p>}
          {notice && <p className="adm-note" role="status">{notice}</p>}
          {err && <p className="adm-error" role="alert">{errText(t, err)}</p>}
          {!ok && !busy && (
            <div className="adm-need" role="status">
              <b>{t('an.need')}</b>
              <ul>{missing.map((m) => <li key={m}>{m}</li>)}</ul>
            </div>
          )}
          <div className="adm-actions">
            <button className="adm-btn adm-btn--solid" type="submit" disabled={busy || !ok}>{t(busy ? 'an.sending' : 'an.send')}</button>
          </div>
        </form>
      </Card>

      <Card title={t('an.past')}>
        {!!data.error && <p className="adm-error" role="alert">{errText(t, orderErrorKey(data.error))}</p>}
        {data.loading && !data.data && <p className="adm-fine" role="status">{t('co.loading')}</p>}
        {data.data && data.data.sent.length === 0 && <p className="adm-fine">{t('an.none')}</p>}
        <div className="adm-list">
          {(data.data?.sent ?? []).map((a) => (
            <div key={a.id} className="adm-item" data-announcement={a.id}>
              <div className="adm-item-text">
                <b>{a.title}</b>
                <span style={{ whiteSpace: 'pre-line' }}>{a.body}</span>
                <span className="adm-fine">{t('an.meta', { when: when(a.sentAt), who: a.byName ?? '', roles: roleNames(a.roles), n: a.recipients })}</span>
              </div>
              {a.email && <Chip tone="mute">{t('an.withMail')}</Chip>}
            </div>
          ))}
        </div>
      </Card>
    </AdminFrame>
  )
}
