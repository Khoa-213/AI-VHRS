import { Wrench } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { clearMaintenance, signOut, useMaintenance } from '../../store/store'
import './maintenance.css'

/**
 * Shown over everything once the backend refused a call with 503 MAINTENANCE: the Admin put the system in maintenance and
 * this account is kept out (customers, or everyone but the Admins). It carries the Admin's own words when there are any.
 * "Try again" reloads the page, which asks the backend again; signing out stays possible.
 */
export default function MaintenanceScreen() {
  const t = useT()
  const note = useMaintenance()
  if (note === null) return null
  return (
    <div className="mt-screen" role="alertdialog" aria-modal="true" aria-labelledby="mt-title" aria-describedby="mt-body">
      <div className="mt-card">
        <Wrench size={40} aria-hidden />
        <h1 id="mt-title">{t('mt.title')}</h1>
        <p id="mt-body">{t('mt.body')}</p>
        {note && <p className="mt-note">{note}</p>}
        <div className="mt-actions">
          <button type="button" className="mt-btn mt-btn--solid" onClick={() => window.location.reload()}>{t('mt.retry')}</button>
          <button type="button" className="mt-btn" onClick={() => { signOut(); clearMaintenance() }}>{t('mt.signOut')}</button>
        </div>
      </div>
    </div>
  )
}
