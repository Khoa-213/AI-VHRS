import { useState } from 'react'
import { LockKey } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { authErrorKey } from '../../services/api'
import { apiChangePassword } from '../../services/auth'
import { passwordChanged, signOut, usePasswordChangeRequired } from '../../store/store'
import './maintenance.css'

const RULE = /^(?=.*[A-Za-z])(?=.*\d).{8,72}$/

/**
 * Over every page while the signed-in account still has the password the Admin chose (`must_change_password`, migration
 * 0042): the backend answers every other call 403 PASSWORD_CHANGE_REQUIRED until it is changed. Signing out stays possible.
 */
export default function PasswordChangeScreen() {
  const t = useT()
  const required = usePasswordChangeRequired()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  if (!required) return null

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    if (!RULE.test(next)) return setErr(t('pc.rule'))
    if (next !== again) return setErr(t('pc.mismatch'))
    setBusy(true)
    setErr('')
    try {
      await apiChangePassword(current, next)
      passwordChanged()
      window.location.reload()                         // every screen asks the backend again, now allowed
    } catch (x) {
      setErr(t(authErrorKey(x)))
    } finally {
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
          <span>{t('pc.current')}</span>
          <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
        </label>
        <label className="pc-field">
          <span>{t('pc.new')}</span>
          <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required aria-describedby="pc-rule" />
        </label>
        <label className="pc-field">
          <span>{t('pc.again')}</span>
          <input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} required />
        </label>
        <p id="pc-rule" className="pc-rule">{t('pc.rule')}</p>
        {err && <p className="mt-note" role="alert">{err}</p>}
        <div className="mt-actions">
          <button type="submit" className="mt-btn mt-btn--solid" disabled={busy}>{busy ? t('pc.saving') : t('pc.save')}</button>
          <button type="button" className="mt-btn" onClick={() => signOut()}>{t('pc.signOut')}</button>
        </div>
      </form>
    </div>
  )
}
