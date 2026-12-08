import { useEffect, useState } from 'react'
import BrandLogo from '../../../components/ui/BrandLogo'
import { ORDER_HREF, svgProps } from '../../../constants'
import { useT } from '../../../i18n'
import ThemeToggle from '../../../components/ui/ThemeToggle'
import LanguageToggle from '../../../components/ui/LanguageToggle'
import NotificationBell from '../../../components/ui/NotificationBell'
import { useUser } from '../../../store/store'
import AccountButton from '../../../components/layout/AccountButton'

type Item = 'features' | 'specs' | 'penmanship' | 'queue'

/** The home page sections the links lead to, in the order of the page. */
const SECTIONS: [string, Item][] = [['modes', 'penmanship'], ['showcase', 'features'], ['queue', 'queue']]

/** The link of the part of the site on screen (owner 2026-12-08): the spec page, or on the home page the section the
 *  reader has scrolled to (none over the hero). Elsewhere (create order, account) no link is chosen. */
function useCurrent(fixed?: Item): Item | null {
  const [onScreen, setOnScreen] = useState<Item | null>(null)
  const home = !fixed && window.location.pathname === '/'
  useEffect(() => {
    if (!home) return
    let frame = 0
    const read = () => {
      frame = 0
      const line = window.innerHeight * 0.4
      let hit: Item | null = null
      for (const [id, item] of SECTIONS) {
        const el = document.getElementById(id)
        if (el && el.getBoundingClientRect().top <= line) hit = item
      }
      setOnScreen(hit)
    }
    const later = () => { if (!frame) frame = requestAnimationFrame(read) }
    read()
    window.addEventListener('scroll', later, { passive: true })
    window.addEventListener('resize', later)
    return () => {
      window.removeEventListener('scroll', later)
      window.removeEventListener('resize', later)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [home])
  return fixed ?? (home ? onScreen : null)
}

/** Floating pill navbar: logo, a lead pill plus a pill group of links, then tools and the call to action. "Features" goes to
 *  the FR3 on the home page, "Robot specs" opens the spec page `/robot` (owner 2026-12-07). The link of the page or
 *  section on screen is the dark one; the others stay plain. */
export default function Header({ current: fixed }: { current?: 'specs' } = {}) {
  const t = useT()
  const user = useUser()
  const current = useCurrent(fixed)
  const mark = (item: Item, kind: 'page' | 'location' = 'location') => (current === item ? kind : undefined)
  return (
    <header className="lp-header">
      <div className="lp-header-inner">
        <a href="/#top" className="lp-logo" aria-label="AI-VHRS">
          <BrandLogo />
        </a>
        <nav className="lp-nav" aria-label={t('nav.features')}>
          <a href="/#showcase" className={`lp-nav-lead${current === 'features' ? '' : ' lp-nav-lead--off'}`} aria-current={mark('features')}>
            <span className="lp-nav-dot" aria-hidden="true" />
            {t('nav.features')}
          </a>
          <div className="lp-nav-group">
            <a href="/robot" aria-current={mark('specs', 'page')}>{t('nav.robotSpecs')}</a>
            <a href="/#modes" aria-current={mark('penmanship')}>{t('nav.penmanship')}</a>
            <a href="/#queue" aria-current={mark('queue')}>{t('nav.orderQueue')}</a>
          </div>
        </nav>
        <div className="lp-actions">
          <div className="lp-tools">
            <button className="lp-icon-btn" aria-label={t('nav.search')}>
              <svg width="18" height="18" viewBox="0 0 24 24" strokeWidth="2" {...svgProps}>
                <circle cx="11" cy="11" r="8" />
                <path d="m21 21-4.3-4.3" />
              </svg>
            </button>
            <ThemeToggle className="lp-icon-btn" />
            <LanguageToggle />
            {user && <NotificationBell variant="landing" />}
            <AccountButton buttonClassName="lp-icon-btn" avatarClassName="vh-avatar" />
          </div>
          <a href={ORDER_HREF} className="lp-start-btn">
            <span className="lp-start-dot" aria-hidden="true">
              <svg width="12" height="12" viewBox="0 0 24 24" strokeWidth="2.4" {...svgProps}>
                <path d="M12 2 22 12 12 22 2 12Z" />
              </svg>
            </span>
            <span>{t('nav.startWriting')}</span>
          </a>
        </div>
      </div>
    </header>
  )
}
