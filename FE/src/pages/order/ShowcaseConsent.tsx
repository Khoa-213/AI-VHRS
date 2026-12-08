import { Check } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import { useT } from '../../i18n'
import { errText, orderErrorKey, setShowcaseConsent } from '../../services/orders'

/**
 * Under the photos of the written piece: may the workshop show them on the home page (`BE/docs/FE_API_GUIDE.md` 7o-2).
 * Not ticked until the customer says yes (null = no answer = not shown). Saved at once on each click, changeable at any
 * time; unticking hides every post of the order on the home page at once. Nothing about the customer is ever shown there.
 */
export default function ShowcaseConsent({ orderId, value }: { orderId: number; value: boolean | null }) {
  const t = useT()
  const [allow, setAllow] = useState<boolean>(value === true)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [err, setErr] = useState('')
  useEffect(() => { setAllow(value === true) }, [value])

  const toggle = async () => {
    if (busy) return
    const next = !allow
    setBusy(true); setErr(''); setNote('')
    try {
      const r = await setShowcaseConsent(orderId, next)
      setAllow(r.consent === true)
      setNote(r.consent ? t('ov.showcase.savedOn') : r.hiddenPosts ? t('ov.showcase.savedOffHidden', { n: r.hiddenPosts }) : t('ov.showcase.savedOff'))
    } catch (e) {
      setErr(errText(t, orderErrorKey(e)))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="ov-showcase">
      <div className={`ov-consent${allow ? ' on' : ''}`}>
        <button type="button" role="checkbox" aria-checked={allow} aria-labelledby={`ov-showcase-${orderId}`} className="ov-check" disabled={busy} onClick={() => void toggle()}>
          {allow && <Check size={14} weight="bold" aria-hidden />}
        </button>
        <span>
          <b id={`ov-showcase-${orderId}`} className="ov-showcase-label" onClick={() => void toggle()}>{t('ov.showcase.label')}</b>
          <span className="ov-showcase-help">{t('ov.showcase.help')}</span>
        </span>
      </div>
      {busy && <p className="ov-showcase-note" role="status">{t('ov.showcase.saving')}</p>}
      {!busy && note && <p className="ov-showcase-note" role="status">{note}</p>}
      {err && <p className="lg-error" role="alert">{err}</p>}
    </div>
  )
}
