import { useEffect, useState } from 'react'
import AdminFrame from '../../components/admin/AdminFrame'
import { Card, Chip } from '../../components/admin/AdminViz'
import { useAsync } from '../../hooks/useAsync'
import { useLang, useT } from '../../i18n'
import type { Job } from '../../services/async'
import { ApiError } from '../../services/api'
import {
  inSwitchRange, listIntegrations, listSettings, listSwitches, resetRateLimits, resetSwitch, saveSetting, saveSwitch, sendTestMail, toggleIntegration,
  type Integration, type MailTest, type RuntimeSwitch, type SettingValue, type SwitchValue, type SystemSetting,
} from '../../services/admin'
import { errText, orderErrorKey } from '../../services/orders'
import { switchNote, switchWhy } from '../../utils/serverWords'

/** Whole-number settings and the range the backend accepts (it checks again and answers `422 INVALID_SETTING`). */
const INT_RANGE: Record<string, [number, number]> = {
  quotation_valid_days: [1, 60],
  deposit_deadline_days: [1, 30],
  accept_reminder_days: [1, 30],
  auto_accept_days: [2, 60],
  eta_cancel_threshold_days: [1, 60],
  max_upload_mb: [1, 20],
  max_pages_per_order: [1, 50],
  image_retention_days: [30, 3650],
}
const ORDER_TYPES = ['OT1_COPY_RESTORE', 'OT2_LEARNED_STYLE', 'OT3_TEMPLATE'] as const
const FEES = ['FLAT_BOX_A5', 'FLAT_BOX_A4', 'TUBE'] as const

/** The parameters in the order a person thinks about them; the group title is one short word above each run of rows. */
const GROUPS: { id: string; keys: string[] }[] = [
  { id: 'quote', keys: ['quotation_valid_days', 'deposit_deadline_days'] },
  { id: 'delivery', keys: ['accept_reminder_days', 'auto_accept_days', 'eta_cancel_threshold_days', 'fallback_shipping_fees'] },
  // Orders that wait too long after production: the balance, and a collection nobody comes for.
  { id: 'followup', keys: ['final_payment_remind_days', 'final_payment_overdue_days', 'pickup_overdue_days', 'pickup_overdue_remind_days',
    'pickup_cancel_after_contact_days', 'pickup_cancel_unreachable_days'] },
  // The schedule is enforced (2026-12-23): when a job may start, and who hears that it did not.
  { id: 'schedule', keys: ['schedule_early_start_min', 'schedule_late_remind_min', 'schedule_late_alert_min'] },
  { id: 'orders', keys: ['order_types_enabled', 'max_upload_mb', 'max_pages_per_order'] },
  { id: 'photos', keys: ['image_retention_days', 'photo_purge_enabled'] },
  { id: 'ai', keys: ['ai_assistant_enabled', 'ai_daily_messages_per_customer', 'ai_daily_model_calls', 'ai_max_tool_calls', 'ai_daily_cost_cap_cents',
    'ot1_recovery_engine', 'ot1_photo_gate', 'ot1_ai_guide_enabled', 'ot1_ai_ink_enabled', 'htr_enabled', 'htr_daily_pages'] },
]

/**
 * Run-time switches come grouped by the backend (`group`), in the backend's order inside a group; this is only the order of
 * the groups on the page. A group the page does not know lands under "Other".
 */
const SWITCH_GROUPS = ['maintenance', 'ops', 'security', 'otp', 'sms', 'carrier', 'payment', 'ai']
const REASON_MIN = 10        // backend: a sensitive switch needs a reason of 10 characters or more

const same = (a: SettingValue, b: SettingValue) => JSON.stringify(a) === JSON.stringify(b)

/** The screen's own words for `key`; for something the backend added later, the backend's label (never a raw key). */
const worded = (t: ReturnType<typeof useT>, key: string, fallback: string) => {
  const s = t(key)
  return s === key ? fallback : s
}

/** One line: what it is and what it does on the left, the value on the right, and a Save button once the value changed. */
function SettingRow({ setting, onSaved }: { setting: SystemSetting; onSaved: Job }) {
  const t = useT()
  const lang = useLang()
  const [value, setValue] = useState<SettingValue>(setting.value)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const k = setting.key
  const changed = !same(value, setting.value)
  // The backend says what each setting is (type, range, choices), so a setting added there gets an editor here at once.
  const range: [number, number] | undefined = setting.type === 'int' && setting.min !== null && setting.max !== null ? [setting.min, setting.max] : INT_RANGE[k]
  const edit = (v: SettingValue) => { setValue(v); setErr('') }
  const name = worded(t, `st.${k}`, lang === 'vi' ? setting.label : k)
  const help = worded(t, `st.help.${k}`, '')

  const save = async () => {
    // Turning purge on deletes customer photos for good: ask first.
    if (k === 'photo_purge_enabled' && value === true && !window.confirm(t('st.purgeConfirm'))) return
    setBusy(true); setErr('')
    try {
      await saveSetting(k, value)
      await onSaved()
    } catch (e) {
      setErr(orderErrorKey(e))
    } finally {
      setBusy(false)
    }
  }

  let editor
  if (range) {
    editor = (
      <input
        className="adm-input adm-num"
        type="number"
        inputMode="numeric"
        min={range[0]}
        max={range[1]}
        value={typeof value === 'number' ? value : ''}
        disabled={busy}
        aria-label={name}
        title={t('st.range', { min: range[0], max: range[1] })}
        onChange={(e) => edit(e.target.value === '' ? 0 : Number(e.target.value))}
      />
    )
  } else if (setting.type === 'choice') {
    editor = (
      <select className="adm-input" value={typeof value === 'string' ? value : ''} disabled={busy} aria-label={name} onChange={(e) => edit(e.target.value)}>
        {setting.options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    )
  } else if (setting.type === 'bool' || k === 'photo_purge_enabled') {
    editor = (
      <label className="adm-switch">
        <input type="checkbox" checked={value === true} disabled={busy} onChange={(e) => edit(e.target.checked)} />
        <i aria-hidden />
        <span>{t(value === true ? 'st.on' : 'st.off')}</span>
      </label>
    )
  } else if ((setting.type === 'order_types' || k === 'order_types_enabled') && Array.isArray(value)) {
    const list = value
    editor = (
      <div className="adm-checks">
        {ORDER_TYPES.map((code) => (
          <label key={code} className="adm-check">
            <input type="checkbox" checked={list.includes(code)} disabled={busy} onChange={(e) => edit(e.target.checked ? [...list, code].sort() : list.filter((x) => x !== code))} />
            <span>{t(`ot.${code}`)}</span>
          </label>
        ))}
      </div>
    )
  } else if ((setting.type === 'fees' || k === 'fallback_shipping_fees') && typeof value === 'object' && !Array.isArray(value)) {
    const fees = value as Record<string, number>
    editor = (
      <div className="adm-fees">
        {FEES.map((code) => (
          <label key={code} className="adm-field">
            {t(`st.fee.${code}`)}
            <input type="number" inputMode="numeric" min={0} max={1000000} value={fees[code] ?? 0} disabled={busy} onChange={(e) => edit({ ...fees, [code]: e.target.value === '' ? 0 : Number(e.target.value) })} />
          </label>
        ))}
      </div>
    )
  } else {
    editor = <pre className="adm-json">{JSON.stringify(value, null, 2)}</pre>
  }

  return (
    <div className="adm-srow">
      <div className="adm-srow-text">
        <b>{name}</b>
        {help && <span>{help}</span>}
      </div>
      <div className="adm-srow-edit">
        {editor}
        {changed && (
          <>
            <button type="button" className="adm-btn adm-btn--solid adm-btn--sm" disabled={busy} onClick={() => void save()}>{t('ad.acc.save')}</button>
            <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={busy} onClick={() => { setValue(setting.value); setErr('') }}>{t('st.undo')}</button>
          </>
        )}
      </div>
      {err && <p className="adm-error" role="alert" style={{ gridColumn: '1 / -1' }}>{errText(t, err)}</p>}
    </div>
  )
}

/**
 * One run-time switch: what it is, the value in force and where it comes from (the server's configuration, or the Admin),
 * and the control. A switch that touches real money or paid messages is not changed by the click alone: the choice opens
 * a small form for the reason and the Admin's password, and only its Confirm button sends it. An option the server has no
 * keys for cannot be chosen; the backend's reason is shown under the row.
 */
function SwitchRow({ item, onChanged }: { item: RuntimeSwitch; onChanged: Job }) {
  const t = useT()
  const lang = useLang()
  /** What the Admin picked and has not confirmed yet (sensitive switches only). */
  const [pending, setPending] = useState<{ value: Exclude<SwitchValue, null> } | { reset: true } | null>(null)
  /** A number being typed (number switches): sent with its Save button, not on every key. */
  const [typed, setTyped] = useState(item.value === null ? '' : String(item.value))
  const current = item.value === null ? '' : String(item.value)         // what `typed` is compared with
  const [reason, setReason] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const unit = item.unit ? worded(t, `rs.unit.${item.unit}`, item.unit) : ''
  const shown = (v: SwitchValue) => (v === null || v === '' ? t('rs.notSet') : typeof v === 'boolean' ? t(v ? 'st.on' : 'st.off') : typeof v === 'number' ? `${v} ${unit}`.trim()
    : item.kind === 'text' ? v : worded(t, `rs.opt.${v}`, v))
  const textOk = item.kind === 'text' && typed.trim() !== ''
  const number = Number(typed)
  const numberOk = item.kind === 'int' && typed.trim() !== '' && inSwitchRange(number, item.min, item.max)
  const name = worded(t, `rs.${item.key}`, lang === 'vi' ? item.label : item.key)
  const help = worded(t, `rs.help.${item.key}`, '')
  const picked = pending && 'value' in pending ? pending.value : item.value

  const send = async (job: Job) => {
    setBusy(true); setErr('')
    try {
      await job()
      setPending(null); setReason(''); setPassword('')
      await onChanged()
    } catch (e) {
      // "Not available" carries the backend's own sentence: which key or endpoint the server lacks (worded per language).
      setErr(e instanceof ApiError && e.code === 'SWITCH_NOT_AVAILABLE' && e.message ? switchWhy(t, lang, e.message) : errText(t, orderErrorKey(e)))
    } finally {
      setBusy(false)
    }
  }
  const pick = (value: Exclude<SwitchValue, null>) => {
    setErr('')
    if (value === item.value) { setPending(null); return }
    if (item.sensitive) setPending({ value })
    else void send(() => saveSwitch(item.key, value))
  }
  const reset = () => {
    setErr('')
    if (item.sensitive) setPending({ reset: true })
    else void send(() => resetSwitch(item.key))
  }
  const confirm = () => {
    if (!pending) return
    void send(() => ('reset' in pending ? resetSwitch(item.key, reason, password) : saveSwitch(item.key, pending.value, reason, password)))
  }
  const blocked = item.options.filter((o) => !o.available)

  return (
    <div className="adm-srow" data-switch={item.key}>
      <div className="adm-srow-text">
        <b>{name}</b>
        {help && <span>{help}</span>}
        <span className="adm-fine">
          {t('rs.server', { v: shown(item.serverValue) })}
          {' · '}
          {!item.overridden ? t('rs.fromServer') : item.updatedByName ? t('rs.byAdmin', { who: item.updatedByName }) : t('rs.byAdminNoName')}
        </span>
      </div>
      <div className="adm-srow-edit">
        {item.sensitive && <Chip tone="warn">{t('rs.sensitive')}</Chip>}
        {item.kind === 'text' ? (
          <>
            <input className="adm-input adm-text" type="text" maxLength={item.maxLength ?? undefined} value={typed} disabled={busy || !!pending} aria-label={name}
              placeholder={t('rs.notSet')} onChange={(e) => { setTyped(e.target.value); setErr('') }} />
            {typed !== current && !pending && (
              <>
                <button type="button" className="adm-btn adm-btn--solid adm-btn--sm" disabled={busy || !textOk} onClick={() => pick(typed.trim())}>{t('ad.acc.save')}</button>
                <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={busy} onClick={() => { setTyped(current); setErr('') }}>{t('st.undo')}</button>
              </>
            )}
          </>
        ) : item.kind === 'int' ? (
          <>
            <input className="adm-input adm-num" type="number" inputMode="numeric" min={item.min ?? undefined} max={item.max ?? undefined} value={typed} disabled={busy || !!pending}
              aria-label={name} title={item.min !== null && item.max !== null ? t('st.range', { min: item.min, max: item.max }) : undefined} onChange={(e) => { setTyped(e.target.value); setErr('') }} />
            {unit && <span className="adm-fine">{unit}</span>}
            {typed !== current && !pending && (
              <>
                <button type="button" className="adm-btn adm-btn--solid adm-btn--sm" disabled={busy || !numberOk} onClick={() => pick(number)}>{t('ad.acc.save')}</button>
                <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={busy} onClick={() => { setTyped(current); setErr('') }}>{t('st.undo')}</button>
              </>
            )}
          </>
        ) : item.kind === 'bool' ? (
          <label className="adm-switch">
            <input type="checkbox" checked={picked === true} disabled={busy} onChange={(e) => pick(e.target.checked)} />
            <i aria-hidden />
            <span>{t(picked === true ? 'st.on' : 'st.off')}</span>
          </label>
        ) : (
          <select className="adm-input" value={String(picked)} disabled={busy} aria-label={name} onChange={(e) => pick(e.target.value)}>
            {item.options.map((o) => <option key={o.value} value={o.value} disabled={!o.available && o.value !== item.value}>{shown(o.value)}</option>)}
          </select>
        )}
        {item.overridden && !pending && typed === current && (
          <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={busy} onClick={reset}>{t('rs.reset')}</button>
        )}
      </div>
      {item.note && switchNote(t, lang, item.note) && <p className="adm-fine adm-swhy" data-note>{switchNote(t, lang, item.note)}</p>}
      {item.kind === 'int' && typed !== current && !numberOk && item.min !== null && item.max !== null && (
        <p className="adm-fine adm-swhy">{t('st.range', { min: item.min, max: item.max })}</p>
      )}
      {blocked.map((o) => (
        <p key={o.value} className="adm-fine adm-swhy" data-blocked={o.value}>{t('rs.unavailable')}: <b>{shown(o.value)}</b>. {o.why ? switchWhy(t, lang, o.why) : ''}</p>
      ))}
      {pending && (
        <div className="adm-sconfirm" role="group" aria-label={t('rs.confirmTitle')}>
          <p className="adm-fine">{'reset' in pending ? t('rs.askReset', { v: shown(item.serverValue) }) : t('rs.ask', { v: shown(pending.value) })} {t('rs.sensitiveNote')}</p>
          <label className="adm-field">
            {t('rs.reason')}
            <input value={reason} maxLength={500} disabled={busy} onChange={(e) => setReason(e.target.value)} />
          </label>
          <label className="adm-field">
            {t('rs.password')}
            <input type="password" autoComplete="current-password" value={password} maxLength={200} disabled={busy} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <div className="adm-srow-edit">
            <button type="button" className="adm-btn adm-btn--solid adm-btn--sm" disabled={busy || reason.trim().length < REASON_MIN || !password} onClick={confirm}>{t('rs.confirm')}</button>
            <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={busy} onClick={() => { setPending(null); setErr('') }}>{t('st.undo')}</button>
          </div>
        </div>
      )}
      {err && <p className="adm-error" role="alert" style={{ gridColumn: '1 / -1' }}>{err}</p>}
    </div>
  )
}

/**
 * Two things the Admin does by hand: a test e-mail to their own address (does the mail server take it?), and forgetting the
 * rate-limit counters when somebody was blocked by mistake (the limit itself stays on).
 */
function Tools() {
  const t = useT()
  const [busy, setBusy] = useState('')
  const [mail, setMail] = useState<MailTest | null>(null)
  const [cleared, setCleared] = useState<number | null>(null)
  const [err, setErr] = useState('')
  const run = async (name: string, job: Job) => {
    setBusy(name); setErr('')
    try { await job() } catch (e) { setErr(errText(t, orderErrorKey(e))) } finally { setBusy('') }
  }
  return (
    <div className="adm-sgroup">
      <div className="adm-srow" data-tool="mail">
        <div className="adm-srow-text">
          <b>{t('tl.mail')}</b>
          <span>{t('tl.mail.help')}</span>
          {mail && (
            <span className={mail.sent ? 'adm-note' : 'adm-error'} role="status">
              {mail.sent ? t(mail.mode === 'LIVE' ? 'tl.mail.sent' : 'tl.mail.console', { to: mail.to }) : t('tl.mail.failed', { why: mail.error ?? '' })}
            </span>
          )}
        </div>
        <div className="adm-srow-edit">
          <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={!!busy} onClick={() => void run('mail', async () => { setMail(null); setMail(await sendTestMail()) })}>{t('tl.mail.send')}</button>
        </div>
      </div>
      <div className="adm-srow" data-tool="rate">
        <div className="adm-srow-text">
          <b>{t('tl.rate')}</b>
          <span>{t('tl.rate.help')}</span>
          {cleared !== null && <span className="adm-note" role="status">{t('tl.rate.done', { n: cleared })}</span>}
        </div>
        <div className="adm-srow-edit">
          <button type="button" className="adm-btn adm-btn--line adm-btn--sm" disabled={!!busy}
            onClick={() => { if (window.confirm(t('tl.rate.ask'))) void run('rate', async () => { setCleared(null); setCleared(await resetRateLimits()) }) }}>{t('tl.rate.clear')}</button>
        </div>
      </div>
      {err && <p className="adm-error" role="alert">{err}</p>}
    </div>
  )
}

/** One line per integration: its name, whether the server has it set up, and (for GHN only) a switch. */
function IntegrationRow({ item, onChanged }: { item: Integration; onChanged: Job }) {
  const t = useT()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const flip = async (next: boolean) => {
    if (!window.confirm(t(next ? 'ig.confirmOn' : 'ig.confirmOff', { name: item.name }))) return
    setBusy(true); setErr('')
    try {
      await toggleIntegration(item.name, next)
      await onChanged()
    } catch (e) {
      setErr(orderErrorKey(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="adm-srow">
      <div className="adm-srow-text">
        <b>{item.name}</b>
        <span>{t(`ig.kind.${item.kind}`)} · <span className="adm-mono">{item.mode}</span></span>
      </div>
      <div className="adm-srow-edit">
        <Chip tone={item.configured ? 'good' : 'warn'}>{t(item.configured ? 'ig.configured' : 'ig.notConfigured')}</Chip>
        {/* a payment gateway the server could run but that takes no new payment now: the Admin's own switch, or test payments refused */}
        {item.kind === 'PAYMENT' && item.configured && !item.enabled && <Chip tone="mute">{t('ig.paused')}</Chip>}
        {item.toggleable ? (
          <label className="adm-switch">
            <input type="checkbox" checked={item.enabled} disabled={busy} onChange={(e) => void flip(e.target.checked)} />
            <i aria-hidden />
            <span>{t(item.enabled ? 'st.on' : 'st.off')}</span>
          </label>
        ) : <span className="adm-fine">{t('ig.serverOnly')}</span>}
      </div>
      {err && <p className="adm-error" role="alert" style={{ gridColumn: '1 / -1' }}>{errText(t, err)}</p>}
    </div>
  )
}

/** Admin only: the business rules the system follows (UC-50) and the state of each integration (UC-49). Secrets never reach the browser. */
export default function Settings() {
  const t = useT()
  const settings = useAsync(listSettings, [])
  const integrations = useAsync(listIntegrations, [])
  const switches = useAsync(listSwitches, [])
  const switchGroups = [...SWITCH_GROUPS, 'other'].map((id) => ({
    id, rows: (switches.data ?? []).filter((s) => (SWITCH_GROUPS.includes(s.group) ? s.group : 'other') === id),
  }))
  // A changed mode shows in the integrations list too.
  const switchChanged = async () => { await Promise.all([switches.reload(), integrations.reload()]) }
  const byKey = new Map((settings.data ?? []).map((s) => [s.key, s]))
  const known = new Set(GROUPS.flatMap((g) => g.keys))
  const extra = (settings.data ?? []).filter((s) => !known.has(s.key))

  // Links from the dashboard land on #integrations.
  const ready = !!integrations.data
  useEffect(() => {
    if (ready && window.location.hash === '#integrations') document.getElementById('integrations')?.scrollIntoView({ behavior: 'smooth' })
  }, [ready])

  return (
    <AdminFrame active="settings" title={t('st.title')}>
      {!!settings.error && <p className="adm-error" role="alert">{errText(t, orderErrorKey(settings.error))}</p>}
      {settings.loading && !settings.data && <p className="adm-fine" role="status">{t('co.loading')}</p>}

      <Card title={t('st.paramsTitle')}>
        {GROUPS.map((g) => {
          const rows = g.keys.map((k) => byKey.get(k)).filter((s): s is SystemSetting => !!s)
          if (!rows.length) return null
          return (
            <div key={g.id} className="adm-sgroup">
              <h3>{t(`adm.st.group.${g.id}`)}</h3>
              {rows.map((s) => (
                // The row restarts from the saved value whenever the server value changes.
                <SettingRow key={`${s.key}-${JSON.stringify(s.value)}`} setting={s} onSaved={async () => { await settings.reload() }} />
              ))}
            </div>
          )
        })}
        {extra.length > 0 && (
          <div className="adm-sgroup">
            <h3>{t('adm.st.group.other')}</h3>
            {extra.map((s) => <SettingRow key={`${s.key}-${JSON.stringify(s.value)}`} setting={s} onSaved={async () => { await settings.reload() }} />)}
          </div>
        )}
      </Card>

      <div id="switches">
        <Card title={t('rs.title')}>
          <p className="adm-fine">{t('rs.lede')}</p>
          {!!switches.error && <p className="adm-error" role="alert">{errText(t, orderErrorKey(switches.error))}</p>}
          {switches.loading && !switches.data && <p className="adm-fine" role="status">{t('co.loading')}</p>}
          {switchGroups.map((g) => g.rows.length > 0 && (
            <div key={g.id} className="adm-sgroup" data-switch-group={g.id}>
              <h3>{t(`rs.group.${g.id}`)}</h3>
              {g.rows.map((s) => <SwitchRow key={`${s.key}-${String(s.value)}-${s.overridden}`} item={s} onChanged={switchChanged} />)}
            </div>
          ))}
        </Card>
      </div>

      <Card title={t('tl.title')}>
        <p className="adm-fine">{t('tl.lede')}</p>
        <Tools />
      </Card>

      <div id="integrations">
        <Card title={t('ig.title')}>
          {!!integrations.error && <p className="adm-error" role="alert">{errText(t, orderErrorKey(integrations.error))}</p>}
          {integrations.loading && !integrations.data && <p className="adm-fine" role="status">{t('co.loading')}</p>}
          <div className="adm-sgroup">
            {(integrations.data ?? []).map((i) => <IntegrationRow key={i.name} item={i} onChanged={async () => { await integrations.reload() }} />)}
          </div>
        </Card>
      </div>
    </AdminFrame>
  )
}
