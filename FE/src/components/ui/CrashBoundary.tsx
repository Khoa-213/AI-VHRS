import { Component, type ErrorInfo, type ReactNode } from 'react'
import { useT } from '../../i18n'
import { reportError } from '../../services/monitoring'
import './maintenance.css'

/** What a person sees when a screen broke: what happened, reload, or go to the home page. */
function CrashScreen() {
  const t = useT()
  return (
    <div className="mt-screen" role="alertdialog" aria-modal="true" aria-labelledby="crash-title" aria-describedby="crash-body">
      <div className="mt-card">
        <h1 id="crash-title">{t('crash.title')}</h1>
        <p id="crash-body">{t('crash.body')}</p>
        <div className="mt-actions">
          <button type="button" className="mt-btn mt-btn--solid" onClick={() => window.location.reload()}>{t('crash.reload')}</button>
          <button type="button" className="mt-btn" onClick={() => window.location.assign('/')}>{t('crash.home')}</button>
        </div>
      </div>
    </div>
  )
}

/**
 * Catches an error thrown while a screen renders (or a screen's code that failed to download after a new deploy), shows
 * `CrashScreen` instead of a blank page and reports it (`services/monitoring.ts`, Sentry when configured).
 */
export default class CrashBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    reportError(error, info.componentStack)
  }

  render() {
    return this.state.failed ? <CrashScreen /> : this.props.children
  }
}
