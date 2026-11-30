import { useState, type FormEvent } from 'react'
import { LockKey } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { PASSWORD_RULE, apiChangePassword } from '../../services/auth'
import { errText, orderErrorKey } from '../../services/orders'
import { passwordChanged, signOut, useMustChangePassword } from '../../store/store'
import './maintenance.css'
import './password-change.css'

/**
 * Over every page while the account must choose its own password (7z-16): an account the Admin made, or whose password
 * the Admin set. Until then the backend refuses everything else with 403 PASSWORD_CHANGE_REQUIRED, so this screen is the
 * only way on. The current password is the one the Admin gave. Signing out stays possible.
 */
export default function PasswordChangeScreen() {
  const t = useT()
  const must = useMustChangePassword()
  const [f, setF] = useState({ current: '', next: '', again: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  if (!must) return null

  const mismatch = !!f.again && f.next !== f.again
  const ok = !!f.current && PASSWORD_RULE.test(f.next) && f.next === f.again && f.next !== f.current
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!ok || busy) return
    setBusy(true)
    setErr('')
    try {
      await apiChangePassword(f.current, f.next)
      passwordChanged()
      // Everything the pages asked while the password was not changed failed: start them again.
      window.location.reload()
    } catch (x) {
      setErr(orderErrorKey(x))
      setBusy(false)
    }
  }

  return (
    <div className="mt-screen" role="alertdialog" aria-modal="true" aria-labelledby="pc-title" aria-describedby="pc-body">
      <form className="mt-card pc-card" onSubmit={(e) => void submit(e)}>
        <LockKey size={40} aria-hidden />
        <h1 id="pc-title">{t('pc.title')}</h1>
        <p id="pc-body">{t('pc.body')}</p>
        <label className="pc-field">
          {t('pc.current')}
          <input type="password" autoComplete="current-password" maxLength={200} value={f.current} disabled={busy} onChange={(e) => setF({ ...f, current: e.target.value })} />
        </label>
        <label className="pc-field">
          {t('pc.next')}
          <input type="password" autoComplete="new-password" maxLength={72} value={f.next} disabled={busy} onChange={(e) => setF({ ...f, next: e.target.value })} />
          <small>{t('reg.passwordHelp')}</small>
        </label>
        <label className="pc-field">
          {t('pc.again')}
          <input type="password" autoComplete="new-password" maxLength={72} value={f.again} disabled={busy} aria-invalid={mismatch} onChange={(e) => setF({ ...f, again: e.target.value })} />
          {mismatch && <small className="pc-bad">{t('pc.mismatch')}</small>}
          {!!f.next && f.next === f.current && <small className="pc-bad">{t('err.samePassword')}</small>}
        </label>
        {err && <p className="pc-error" role="alert">{errText(t, err)}</p>}
        <div className="mt-actions">
          <button type="submit" className="mt-btn mt-btn--solid" disabled={!ok || busy}>{t('pc.save')}</button>
          <button type="button" className="mt-btn" disabled={busy} onClick={() => { signOut(); passwordChanged() }}>{t('mt.signOut')}</button>
        </div>
      </form>
    </div>
  )
}
