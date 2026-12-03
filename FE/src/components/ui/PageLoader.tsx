import { useEffect, useState } from 'react'
import { useT } from '../../i18n'
import { useTheme } from '../../store/theme'
import BrandLogo from './BrandLogo'
import './page-loader.css'

/** One cursive line, written by the pen while the page loads: the product is a robot that writes by hand. */
const LINE = 'M14 62 C30 18 52 14 48 46 C45 72 64 74 78 44 C90 18 112 16 112 48 C112 70 134 70 148 40 C158 20 178 18 182 46 C186 70 206 66 222 38 C232 22 252 24 256 50 C259 66 278 62 306 44'

/** When the last loading page closed: one that opens right after (code fetched, then the screen's data) shows at once. */
let closedAt = 0
function justClosed() {
  return Date.now() - closedAt <= 500
}

/**
 * The loading page (owner 2026-12-03: "a page of its own, not a skeleton"). It covers the whole window while a workshop
 * screen waits for its first answer and while a screen's code is fetched. It ground shows at once and its logo and words after 180 ms,
 * so a fast answer never flashes them, and after 6 s it says why it can take long: the server sleeps when nobody used it for a while.
 */
export default function PageLoader() {
  const t = useT()
  const theme = useTheme()
  const [slow, setSlow] = useState(false)
  const [instant] = useState(justClosed)
  useEffect(() => {
    const h = window.setTimeout(() => setSlow(true), 6000)
    return () => {
      window.clearTimeout(h)
      closedAt = Date.now()
    }
  }, [])
  return (
    <div className={`pg-loader ${theme === 'dark' ? 'dark' : 'light'}${instant ? ' instant' : ''}`} role="status" aria-live="polite">
      <div className="pg-loader-box">
        <div className="pg-loader-logo"><BrandLogo /></div>
        <div className="pg-loader-sheet" aria-hidden>
          <svg viewBox="0 0 320 90">
            <path className="pg-loader-rule" d="M10 76H310" />
            <path className="pg-loader-ink" d={LINE} pathLength={1} />
            <circle className="pg-loader-pen" r="4.5" style={{ offsetPath: `path('${LINE}')` }} />
          </svg>
        </div>
        <p className="pg-loader-title">{t('ld.title')}</p>
        <p className={`pg-loader-note${slow ? ' on' : ''}`}>{slow ? t('ld.slow') : t('ld.sub')}</p>
        <div className="pg-loader-bar" aria-hidden><i /></div>
      </div>
    </div>
  )
}
