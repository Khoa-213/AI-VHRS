import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/theme.css'
import './index.css'
import './styles/shell.css'
import './store/theme'
import App from './App.tsx'
import { startSession } from './store/store'
import { currentLang, loadLang } from './i18n'
import { startMonitoring } from './services/monitoring'
import './styles/responsive.css'

// Error reports to Sentry, only when VITE_SENTRY_DSN is set (services/monitoring.ts).
startMonitoring()

// Check the saved sign-in against the backend before the first render settles.
startSession()

// The saved language's words are fetched before the first render, so no screen shows English first.
void loadLang(currentLang()).finally(() => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
})
