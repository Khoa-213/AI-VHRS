import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, Clock, Sparkle, X } from '@phosphor-icons/react'
import { useLang, useT } from '../../../i18n'
import { ApiError } from '../../../services/api'
import { acceptAiPolicy, aiChatPolicy, type AiPolicy } from '../../../services/orderAi'
import { errText, orderErrorKey } from '../../../services/orders'
import { useBackdropClose } from '../../../hooks/useBackdropClose'
import BrandLogo from '../../../components/ui/BrandLogo'
import { PolicyBody } from '../../order/PrivacyDialog'

interface Props {
  /** The customer ticked the box and the backend recorded it. */
  onAccepted: () => void
  /** Closed without agreeing: Create Order stays on "By myself". */
  onDecline: () => void
}

/**
 * Asked every time the customer turns the assistant on. The policy comes from `GET /privacy-policy/ai-chat`; ticking the box
 * records the consent (`POST /me/assistant/consent`) and closes the dialog. There is no other way into the assistant.
 */
export default function AiPolicyDialog({ onAccepted, onDecline }: Props) {
  const t = useT()
  const language = useLang()
  const dialog = useRef<HTMLDialogElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const sheet = useRef<HTMLElement>(null)
  const [progress, setProgress] = useState(0)
  const [loadedPolicy, setPolicy] = useState<AiPolicy | null>(null)
  const policy = loadedPolicy?.language === language ? loadedPolicy : null
  const request = useRef(0)
  const [loadErr, setLoadErr] = useState('')
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState('')

  const load = useCallback(() => {
    const current = ++request.current
    setLoadErr('')
    setPolicy(null)
    aiChatPolicy(language, t).then((p) => {
      if (current === request.current) setPolicy(p)
    }).catch((error: unknown) => {
      if (current === request.current) setLoadErr(t(error instanceof Error && error.message === 'err.policyTranslation' ? 'err.policyTranslation' : 'oa.policy.loadErr'))
    })
  }, [language, t])

  useEffect(() => {
    load()
    return () => { request.current++ }
  }, [load])

  useEffect(() => {
    const el = dialog.current!
    const before = document.body.style.overflow
    el.showModal()
    document.body.style.overflow = 'hidden'
    return () => {
      el.close()
      document.body.style.overflow = before
    }
  }, [])

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    el.scrollTop = 0
    const measure = () => {
      const max = el.scrollHeight - el.clientHeight
      setProgress(!policy ? 0 : max <= 0 ? 1 : Math.min(1, el.scrollTop / max))
    }
    measure()
    el.addEventListener('scroll', measure, { passive: true })
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    if (sheet.current) observer.observe(sheet.current)
    return () => {
      el.removeEventListener('scroll', measure)
      observer.disconnect()
    }
  }, [policy])

  const agree = async () => {
    if (!policy || saving) return
    setSaving(true)
    setErr('')
    try {
      await acceptAiPolicy(policy.version)
      onAccepted()
    } catch (e) {
      setSaving(false)
      if (e instanceof ApiError && e.code === 'POLICY_VERSION_CHANGED') {
        setErr(t('oa.policy.changed'))
        load()
      } else setErr(errText(t, orderErrorKey(e)))
    }
  }

  const close = () => {
    if (!saving) onDecline()
  }
  const backdrop = useBackdropClose(close)

  return (
    <dialog ref={dialog} className="oap pv" aria-labelledby="oap-title" aria-describedby="oap-lede" aria-busy={saving || (!policy && !loadErr)}
      onCancel={(e) => { e.preventDefault(); close() }}
      {...backdrop}>
      <div className="oap-card">
        <div className="pv-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)} aria-label={t('ov.privacyProgress')}>
          <span style={{ width: `${progress * 100}%` }} />
        </div>
        <header className="oap-head">
          <span className="oa-avatar" aria-hidden="true"><Sparkle weight="fill" /></span>
          <div className="oap-titles">
            <span className="oap-eyebrow">{t('oa.title')}</span>
            <h2 id="oap-title">{policy?.title ?? t('oa.policy.title')}</h2>
            {policy && <span className="oap-ver">{t('oa.policy.version', { v: policy.version })}</span>}
          </div>
          <button type="button" className="oa-tool" aria-label={t('oa.policy.close')} title={t('oa.policy.close')} disabled={saving} onClick={close}>
            <X aria-hidden="true" weight="bold" />
          </button>
        </header>

        <div className="oap-body pv-desk" ref={scroller} tabIndex={0} autoFocus aria-label={t('oa.policy.title')}>
          <article className="pv-sheet oap-sheet" ref={sheet}>
            <header className="pv-head">
              <span className="pv-logo"><BrandLogo theme="light" /></span>
              <div className="pv-org">
                <b>{t('ov.pvWorkshop')}</b>
                <span>{t('ov.pvTagline')}</span>
                <span>{t('ov.pvDocKind')}</span>
              </div>
            </header>
            <div className="pv-rule" aria-hidden="true" />
            <p className="pv-dear">{t('ov.pvDear')}</p>
            <p id="oap-lede" className="oap-lede">{t('oa.policy.lede')}</p>

            {policy && (policy.providers.length > 0 || policy.retentionDays != null) && (
              <ul className="oap-facts">
                {policy.providers.length > 0 && (
                  <li><Sparkle aria-hidden="true" /><span><b>{t('oa.policy.providers')}</b> {policy.providers.join(', ')}</span></li>
                )}
                {policy.retentionDays != null && (
                  <li><Clock aria-hidden="true" /><span>{t('oa.policy.retention', { n: policy.retentionDays })}</span></li>
                )}
              </ul>
            )}

            {loadErr ? (
              <div className="oap-state" role="alert">
                <p>{loadErr}</p>
                <button type="button" className="oa-btn oa-btn--line" onClick={load}>{t('oa.policy.retry')}</button>
              </div>
            ) : !policy ? (
              <div className="oap-state" role="status">
                <span className="oap-skel" /><span className="oap-skel" /><span className="oap-skel oap-skel--short" />
                <span className="oa-sr">{t('oa.policy.loading')}</span>
              </div>
            ) : (
              <>
                {policy.sections.length ? (
                  policy.sections.map((s, i) => {
                    const heading = /^(\d+)[.)]\s+(.+)$/.exec(s.title)
                    return (
                      <section key={i} className="oap-sec pv-body">
                        <div className="oap-sec-head">
                          <span className="oap-sec-num" aria-hidden="true">{(heading?.[1] ?? String(i + 1)).padStart(2, '0')}</span>
                          <h3>{heading?.[2] ?? s.title}</h3>
                        </div>
                        <PolicyBody body={s.body} />
                      </section>
                    )
                  })
                ) : (
                  <div className="pv-body"><PolicyBody body={policy.body} /></div>
                )}
                <footer className="pv-sheet-foot">
                  <b>AI-VHRS</b> · {t('ov.pvWorkshop')} · {t('oa.policy.version', { v: policy.version })}
                </footer>
              </>
            )}
          </article>
        </div>

        <footer className="oap-foot">
          <label className={`oap-agree${saving ? ' busy' : ''}`}>
            <input type="checkbox" checked={saving} disabled={!policy || saving} onChange={(e) => { if (e.target.checked) void agree() }} />
            <span>{t('oa.policy.agree')}</span>
          </label>
          <div className="oap-row">
            <p className={`oap-hint${err ? ' oap-hint--err' : ''}`} role={err ? 'alert' : 'status'}>
              {err || t(saving ? 'oa.policy.saving' : 'oa.policy.hint')}
            </p>
            <button type="button" className="oap-decline" disabled={saving} onClick={close}>
              <span>{t('oa.policy.decline')}</span><ArrowRight aria-hidden="true" />
            </button>
          </div>
        </footer>
      </div>
    </dialog>
  )
}
