import { useState } from 'react'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import { Link, navigate } from '../../router/router'
import { errText, orderErrorKey } from '../../services/orders'
import { createStyle, deleteStyle, listStyles, type Style } from '../../services/styles'
import StyleGuide from './StyleGuide'
import './styles.css'

/**
 * The customer's own handwriting (OT-2): the styles they are building or have had approved. A new one opens the writer
 * (`/account/styles/:id`), where the sheet is written on the screen or photographed.
 */
export default function StylesSection() {
  const t = useT()
  const locale = useLocale()
  const [tick, setTick] = useState(0)
  const list = useAsync(listStyles, [tick])
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [keep, setKeep] = useState(false)
  const [right, setRight] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const create = async () => {
    setErr('')
    setBusy(true)
    try {
      const s = await createStyle(name.trim(), keep)
      navigate(`/account/styles/${s.id}`)
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(false)
    }
  }
  const remove = async (s: Style) => {
    if (!window.confirm(t('hs.confirmDelete', { name: s.name }))) return
    setErr('')
    try {
      await deleteStyle(s.id)
      setTick((n) => n + 1)
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    }
  }

  return (
    <div className="hs">
      <div className="ac-h2-row">
        <h2 className="ac-h2">{t('hs.title')}</h2>
        {!creating && <button type="button" className="co-btn co-btn--line co-btn--sm" onClick={() => setCreating(true)}>{t('hs.new')}</button>}
      </div>
      <p className="hs-intro">{t('hs.intro')}</p>
      <StyleGuide open={list.data?.length === 0} />

      {creating && (
        <form className="hs-new" onSubmit={(e) => { e.preventDefault(); void create() }}>
          <label className="hs-field">
            <span>{t('hs.name')}</span>
            <input value={name} maxLength={150} placeholder={t('hs.namePh')} onChange={(e) => setName(e.target.value)} autoFocus />
          </label>
          <label className="hs-check"><input type="checkbox" checked={right} onChange={(e) => setRight(e.target.checked)} /><span>{t('hs.right')}</span></label>
          <label className="hs-check"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} /><span>{t('hs.keep')}</span></label>
          <div className="hs-actions">
            <button type="submit" className="co-btn co-btn--solid co-btn--sm" disabled={busy || !name.trim() || !right}>{t('hs.create')}</button>
            <button type="button" className="co-btn co-btn--ghost co-btn--sm" disabled={busy} onClick={() => setCreating(false)}>{t('hs.cancel')}</button>
          </div>
        </form>
      )}
      {err && <p className="lg-error" role="alert">{err}</p>}
      {!!list.error && <p className="lg-error" role="alert">{errText(t, orderErrorKey(list.error))}</p>}

      {list.data && list.data.length === 0 && !creating && <p className="hs-empty">{t('hs.none')}</p>}
      {!!list.data?.length && (
        <ul className="hs-list">
          {list.data.map((s) => (
            <li key={s.id} className={`hs-row hs-row--${s.status.toLowerCase()}`}>
              <Link to={`/account/styles/${s.id}`} className="hs-row-main">
                <span className="hs-row-name">{s.name}</span>
                <span className="hs-row-meta">
                  <i className="hs-dot" aria-hidden />
                  {t(`hs.st.${s.status}`)}
                  {' · '}
                  {t('hs.coverage', { pct: Math.round(s.coveragePct) })}
                  {' · '}
                  {new Date(s.createdAt).toLocaleDateString(locale, { day: 'numeric', month: 'short', year: 'numeric' })}
                </span>
              </Link>
              <button type="button" className="hs-row-del" onClick={() => void remove(s)}>{t('hs.delete')}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
