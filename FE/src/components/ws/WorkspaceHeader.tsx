import type { ReactNode } from 'react'
import { useT } from '../../i18n'
import { Link } from '../../router/router'
import { useUser } from '../../store/store'
import AppearanceSwitch from '../ui/AppearanceSwitch'
import BrandLogo from '../ui/BrandLogo'
import LanguageToggle from '../ui/LanguageToggle'
import NotificationBell from '../ui/NotificationBell'
import '../ui/language.css'
import './ws.css'
import './workshop.css'
import './staff-ui.css'
import './staff-theme.css'
import './staff-depth.css'

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?'

/** Where the logo of each internal role leads, and the words for the role under the name. */
export function workspaceOf(apiRole: string | undefined): { home: string; homeLabel: string; roleKey: string } {
  if (apiRole === 'ADMIN') return { home: '/admin', homeLabel: 'rail.adminMark', roleKey: 'role.admin' }
  if (apiRole === 'TECHNICAL_STAFF') return { home: '/tech', homeLabel: 'rail.staffMark', roleKey: 'role.technician' }
  if (apiRole === 'MANAGER') return { home: '/staff', homeLabel: 'rail.staffMark', roleKey: 'wk.roleManager' }
  return { home: '/staff', homeLabel: 'rail.staffMark', roleKey: 'wk.roleStaff' }
}

/**
 * The top bar of every internal workspace (Staff, Manager, Admin, and the Technician's account page): logo, notifications,
 * appearance, language and the profile link. It must sit inside `.ws.ws-staff`. `menu` is the button that opens the
 * sidebar drawer on small screens, left out where there is no sidebar.
 */
export default function WorkspaceHeader({ menu, themeClass = 'staff-theme' }: { menu?: ReactNode; themeClass?: string }) {
  const t = useT()
  const user = useUser()
  const { home, homeLabel, roleKey } = workspaceOf(user?.apiRole)
  const name = user?.name ?? ''
  return (
    <header className="staff-header">
      <div className="staff-header-brand">
        {menu}
        <Link to={home} className="staff-brand" aria-label={t(homeLabel)}><BrandLogo /></Link>
      </div>
      <div className="staff-header-tools">
        <NotificationBell variant="ws" />
        <AppearanceSwitch className={themeClass} />
        <LanguageToggle />
        <div className="staff-user">
          <Link to="/account/profile" className="staff-user-button" aria-label={t('acct.nav.profile')} title={t('acct.nav.profile')}>
            <span className="avatar">{initials(name)}</span><span className="staff-user-name">{name}<small>{t(roleKey)}</small></span>
          </Link>
        </div>
      </div>
    </header>
  )
}
