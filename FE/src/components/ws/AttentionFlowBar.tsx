import { navigate } from '../../router/router'
import { CaretLeft, CaretRight, CheckCircle, X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { endFlow, goToStep, useFlow } from './attentionFlow'

/**
 * The guide shown on every Manager screen while the Manager walks through what needs attention: which step this is,
 * what it is, and the way to the previous / next one. The last step's button ends the walk and goes back to the dashboard.
 */
export default function AttentionFlowBar() {
  const t = useT()
  const flow = useFlow()
  if (!flow) return null
  const { steps, at } = flow
  const step = steps[at]
  const next = steps[at + 1]
  const go = (i: number) => { goToStep(i); navigate(steps[i].to) }
  const finish = () => { endFlow(); navigate('/staff') }

  return (
    <nav className={`mgr-flow ${step.tone}`} aria-label={t('mgr.flow.label')}>
      <div className="mgr-flow-steps" aria-hidden>
        {steps.map((s, i) => (
          <button key={i} type="button" tabIndex={-1} className={`${i === at ? 'on' : ''}${i < at ? ' done' : ''}`} title={s.title} onClick={() => go(i)} />
        ))}
      </div>
      <div className="mgr-flow-text">
        <span className="mgr-flow-count">{t('mgr.flow.step', { i: at + 1, n: steps.length })}</span>
        <b>{step.title}</b>
        {next && <span className="mgr-flow-next">{t('mgr.flow.nextIs', { title: next.title })}</span>}
      </div>
      <div className="mgr-flow-actions">
        <button type="button" className="mgr-flow-btn" disabled={at === 0} onClick={() => go(at - 1)}>
          <CaretLeft size={15} aria-hidden /> {t('mgr.flow.prev')}
        </button>
        {next ? (
          <button type="button" className="mgr-flow-btn primary" onClick={() => go(at + 1)}>
            {t('mgr.flow.next')} <CaretRight size={15} aria-hidden />
          </button>
        ) : (
          <button type="button" className="mgr-flow-btn primary" onClick={finish}>
            <CheckCircle size={16} aria-hidden /> {t('mgr.flow.done')}
          </button>
        )}
        <button type="button" className="mgr-flow-x" aria-label={t('mgr.flow.end')} title={t('mgr.flow.end')} onClick={endFlow}>
          <X size={15} aria-hidden />
        </button>
      </div>
    </nav>
  )
}
