import { useState } from 'react'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import type { Job } from '../../services/async'
import { markPickupContact, pickupFollowup, type ContactResult } from '../../services/managerOps'
import { errText, orderErrorKey } from '../../services/orders'
import type { WorkOrder } from '../../services/workshop'
import { useUser } from '../../store/store'
import { isManagerRole } from './RequireStaff'

const NOTE_MIN = 5          // backend: POST /manager/orders/{id}/pickup-contact

/**
 * An order nobody comes to collect (owner's rule, 2026-11-30). After the overdue days the Managers are told, and told again
 * every day, until one of them records here what came of calling the customer: reached (the order is cancelled 7 days
 * later if it is still there) or not reached (3 days later). The countdown starts with the record, never before, and a new
 * record starts it again. The customer is told the last moment in the app, by e-mail and by SMS. When the order is
 * cancelled nothing is given back. Manager only; the days come from the backend.
 */
export default function PickupFollowup({ order, onChanged }: { order: WorkOrder; onChanged: Job }) {
  const t = useT()
  const locale = useLocale()
  const user = useUser()
  const shown = isManagerRole(user?.apiRole) && order.status === 'READY_TO_DELIVER' && order.deliveryMethod === 'PICKUP'
  const state = useAsync(() => (shown ? pickupFollowup(order.id) : Promise.resolve(null)), [shown, order.id, order.status], 60000)
  const [result, setResult] = useState<ContactResult>('CONTACTED')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [notice, setNotice] = useState('')

  if (!shown) return null
  const s = state.data
  const when = (iso: string) => new Date(iso).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
  const text = note.trim()
  const days = result === 'CONTACTED' ? s?.contactedDays : s?.unreachableDays
  const channels = t(s?.smsEnabled ? 'pf.channels.sms' : 'pf.channels.plain')

  const save = async () => {
    if (busy || !s || text.length < NOTE_MIN) return
    if (!window.confirm(t(`pf.ask.${result}`, { code: order.code, n: days ?? 0, channels }))) return
    setBusy(true); setErr(''); setNotice('')
    try {
      const done = await markPickupContact(order.id, result, text)
      setNote('')
      // Text SMS is off unless the Admin switched it on: then nothing was tried and nothing is said about it.
      const sms = done.sms && done.sms !== 'OFF' ? ` ${t(`pf.sms.${done.sms}`)}` : ''
      setNotice(`${t('pf.saved', { when: done.mark ? when(done.mark.cancelAt) : '' })}${sms}`)
    } catch (e) {
      setErr(orderErrorKey(e))
    } finally {
      await state.reload()
      await onChanged()
      setBusy(false)
    }
  }

  return (
    <section className="wk-block" aria-label={t('pf.title')}>
      <h3>{t('pf.title')}</h3>
      {state.loading && !s && <p className="sd-sub" role="status">{t('co.loading')}</p>}
      {state.error != null && <p className="lg-error" role="alert">{errText(t, orderErrorKey(state.error))}</p>}
      {s?.applies && (
        <>
          <dl className="wk-rows">
            <div><dt>{t('pf.waited')}</dt><dd>{t('pf.waitedValue', { n: s.waitedDays, limit: s.overdueDays })}</dd></div>
            {s.mark && <div><dt>{t('pf.cancelAt')}</dt><dd>{when(s.mark.cancelAt)}</dd></div>}
          </dl>
          {!s.overdue && <p className="sd-sub">{t('pf.inTime', { limit: s.overdueDays })}</p>}
          {s.overdue && !s.mark && <p className="wk-warn" role="status">{t('pf.overdue')}</p>}
          {s.mark && (
            <p className="wk-warn" role="status">
              <b>{t(`pf.mark.${s.mark.result}`)}</b>{' '}
              {t('pf.markBy', { who: s.mark.markedBy || '–', when: when(s.mark.markedAt) })}
              {s.mark.note && <span style={{ display: 'block' }}>{s.mark.note}</span>}
              <span style={{ display: 'block' }}>{t('pf.willCancel', { when: when(s.mark.cancelAt) })}</span>
            </p>
          )}
          {notice && <p className="sp-notice" role="status">{notice}</p>}
          {err && <p className="lg-error" role="alert">{errText(t, err)}</p>}
          {s.overdue && (
            <fieldset className="sp-form" disabled={busy}>
              <legend>{t(s.mark ? 'pf.again' : 'pf.record')}</legend>
              <div className="vh-stack" style={{ gap: 6 }} role="radiogroup" aria-label={t('pf.record')}>
                {(['CONTACTED', 'UNREACHABLE'] as const).map((r) => (
                  <label key={r} className="wk-check">
                    <input type="radio" name={`pf-${order.id}`} checked={result === r} onChange={() => setResult(r)} />
                    {t(`pf.option.${r}`, { n: r === 'CONTACTED' ? s.contactedDays : s.unreachableDays })}
                  </label>
                ))}
              </div>
              <label className="vh-label">{t('pf.note')}
                <textarea className="vh-textarea" rows={2} maxLength={1000} value={note} placeholder={t('pf.notePh')} onChange={(ev) => setNote(ev.target.value)} />
              </label>
              <p className="sd-sub">{t('pf.help', { channels })}</p>
              <button type="button" className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || text.length < NOTE_MIN} onClick={() => void save()}>
                {t(busy ? 'mgr.working' : 'pf.save')}
              </button>
            </fieldset>
          )}
        </>
      )}
    </section>
  )
}
