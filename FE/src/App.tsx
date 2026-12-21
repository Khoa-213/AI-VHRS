import MaintenanceScreen from './components/ui/MaintenanceScreen'
import CrashBoundary from './components/ui/CrashBoundary'
import PasswordChangeScreen from './components/ui/PasswordChangeScreen'
import type { Section } from './pages/account/Account'
import Landing from './pages/landing/Landing'
import SignInDialog from './pages/create-order/SignInDialog'
import { closeAuth, openAuth, useAuthDialog } from './store/authDialog'


import RequireStaff from './pages/staff/RequireStaff'
import ChatDock from './components/ui/ChatDock'
import PhoneReminderDialog from './components/account/PhoneReminderDialog'
import { matchOrderRoute, navigate, useInterceptLinks, usePath } from './router/router'
import { lazy, Suspense, useEffect } from 'react'
import PageLoader from './components/ui/PageLoader'
import { useUser } from './store/store'

/*
 * Each screen's code is its own file, fetched when the screen is first opened (speed review 2026-12-03): the first visit
 * downloads the landing page and the shared parts, not every screen of every role. The loading page covers the wait.
 */
const Account = lazy(() => import('./pages/account/Account'))
const StyleWriter = lazy(() => import('./pages/account/StyleWriter'))
const CreateOrder = lazy(() => import('./pages/create-order/CreateOrder'))
const DrawStudio = lazy(() => import('./pages/create-order/DrawStudio'))
const AdminDashboard = lazy(() => import('./pages/admin/AdminDashboard'))
const Accounts = lazy(() => import('./pages/admin/Accounts'))
const Announcements = lazy(() => import('./pages/admin/Announcements'))
const AuditLog = lazy(() => import('./pages/admin/AuditLog'))
const Settings = lazy(() => import('./pages/admin/Settings'))
const Refunds = lazy(() => import('./pages/staff/Refunds'))
const Approvals = lazy(() => import('./pages/staff/Approvals'))
const Reports = lazy(() => import('./pages/staff/Reports'))
const Robots = lazy(() => import('./pages/staff/Robots'))
const Reviews = lazy(() => import('./pages/staff/Reviews'))
const ShowcaseManager = lazy(() => import('./pages/staff/ShowcaseManager'))
const Catalog = lazy(() => import('./pages/staff/Catalog'))
const Pricing = lazy(() => import('./pages/staff/Pricing'))
const Schedule = lazy(() => import('./pages/staff/Schedule'))
const Workbench = lazy(() => import('./pages/staff/Workbench'))
const ManagerDashboard = lazy(() => import('./pages/staff/ManagerDashboard'))
const StaffDashboard = lazy(() => import('./pages/staff/StaffDashboard'))
const TechDesktopOnly = lazy(() => import('./pages/TechDesktopOnly'))
const Delivery = lazy(() => import('./pages/order/Delivery'))
const Deposit = lazy(() => import('./pages/order/Deposit'))
const OrderReview = lazy(() => import('./pages/order/OrderReview'))
const PrivacyPreview = lazy(() => import('./pages/order/PrivacyPreview'))
const PaymentResult = lazy(() => import('./pages/order/PaymentResult'))
const ResetPassword = lazy(() => import('./pages/login/ResetPassword'))
const Verify = lazy(() => import('./pages/verify/Verify'))
const RobotSpecs = lazy(() => import('./pages/robot/RobotSpecs'))

/** Workshop screens, fetched in the background once a Staff or Manager is signed in, so moving between them never waits. */
const workshopScreens = () => Promise.all([
  import('./pages/staff/Refunds'),
  import('./pages/staff/Approvals'),
  import('./pages/staff/Reports'),
  import('./pages/staff/Robots'),
  import('./pages/staff/Reviews'),
  import('./pages/staff/ShowcaseManager'),
  import('./pages/staff/Catalog'),
  import('./pages/staff/Pricing'),
  import('./pages/staff/Schedule'),
  import('./pages/staff/Workbench'),
  import('./pages/staff/ManagerDashboard'),
  import('./pages/staff/StaffDashboard'),
])

/**
 * Where a signed-in person may be. Workshop accounts live under /staff and technicians under /tech (plus /account and
 * /login), customers stay out of both. Anything else is sent home, so a trimmed address never lands on the wrong site.
 */
function homeFor(role: string | undefined, path: string): string | null {
  const own = role === 'staff' ? '/staff' : role === 'technician' ? '/tech' : role === 'admin' ? '/admin' : null
  if (own) return path === own || path.startsWith(own + '/') || /^\/(account|login|reset-password)(\/|$)/.test(path) ? null : own
  if (role === 'customer' && /^\/(staff|tech|admin)(\/|$)/.test(path)) return '/'
  return null
}

function Routes() {
  const path = usePath()
  const user = useUser()
  const workshop = user?.role === 'staff'
  useEffect(() => {
    if (!workshop) return
    const idle = window.requestIdleCallback ?? ((cb: () => void) => window.setTimeout(cb, 1500))
    idle(() => void workshopScreens().catch(() => undefined))
  }, [workshop])
  const legacyAuth = path === '/login' || path === '/register'
  useEffect(() => {
    if (legacyAuth) {
      const next = new URLSearchParams(window.location.search).get('next') ?? undefined
      navigate('/', { replace: true })
      openAuth(path === '/register' ? 'register' : 'login', next)
    }
  }, [legacyAuth, path])
  // The studio was dropped (owner, 2026-12-03): its old links open the drafts of the account.
  const redirect = /^\/studio(\/|$)/.test(path) ? '/account/drafts' : homeFor(user?.role, path)
  useEffect(() => {
    if (redirect) navigate(redirect, { replace: true })
  }, [redirect])
  if (redirect) return null

  const draw = /^\/create-order\/draw\/(\d+)\/?$/.exec(path)
  if (draw) return <DrawStudio key={draw[1]} orderId={Number(draw[1])} />
  // One instance for the whole flow: the draft is created on the server mid-form and the address follows.
  const draft = /^\/create-order\/draft\/(\d+)\/?$/.exec(path)
  if (draft) return <CreateOrder key="create" orderId={Number(draft[1])} />
  if (path === '/create-order' || path === '/create-order/draw') return <CreateOrder key="create" />
  // The FR3 spec page, public (owner 2026-12-07).
  if (path === '/robot') return <RobotSpecs />
  // The public certificate check behind the QR code (U8).
  if (path === '/verify') return <Verify />
  const verify = /^\/verify\/([^/]+)\/?$/.exec(path)
  if (verify) return <Verify code={decodeURIComponent(verify[1])} />
  const styleWriter = /^\/account\/styles\/(\d+)\/?$/.exec(path)
  if (styleWriter) return <StyleWriter key={styleWriter[1]} id={Number(styleWriter[1])} />
  const account = /^\/account(?:\/([^/]+))?\/?$/.exec(path)
  if (account) {
    const known: Section[] = ['orders', 'tracking', 'drafts', 'styles', 'preferences', 'profile']
    const section = known.find((s) => s === account[1]) ?? 'overview'
    return <Account section={section} />
  }

  if (path === '/staff') return <RequireStaff>{user?.apiRole === 'MANAGER' ? <ManagerDashboard /> : <StaffDashboard />}</RequireStaff>
  const staffReview = /^\/staff\/review(?:\/(\d+))?\/?$/.exec(path)
  if (staffReview) {
    return (
      <RequireStaff>
        <Workbench key="review" id={staffReview[1] ? Number(staffReview[1]) : undefined} />
      </RequireStaff>
    )
  }
  const fulfillment = /^\/staff\/fulfillment(?:\/(\d+))?\/?$/.exec(path)
  if (fulfillment) return <RequireStaff><Workbench key="fulfillment" fulfillment id={fulfillment[1] ? Number(fulfillment[1]) : undefined} /></RequireStaff>
  if (path === '/staff/refunds') return <RequireStaff><Refunds /></RequireStaff>
  if (path === '/staff/showcase') return <RequireStaff><ShowcaseManager /></RequireStaff>
  if (path === '/staff/catalog') return <RequireStaff manager><Catalog /></RequireStaff>
  if (path === '/staff/pricing') return <RequireStaff manager><Pricing /></RequireStaff>
  if (path === '/staff/approvals') return <RequireStaff manager><Approvals /></RequireStaff>
  if (path === '/staff/reports') return <RequireStaff manager><Reports /></RequireStaff>
  if (path === '/staff/robots') return <RequireStaff manager><Robots /></RequireStaff>
  if (path === '/staff/reviews') return <RequireStaff manager><Reviews /></RequireStaff>
  const schedule = /^\/staff\/schedule(?:\/(\d+))?\/?$/.exec(path)
  if (schedule) {
    return (
      <RequireStaff manager>
        <Schedule id={schedule[1] ? Number(schedule[1]) : undefined} />
      </RequireStaff>
    )
  }

  if (path === '/admin') return <RequireStaff role="admin"><AdminDashboard /></RequireStaff>
  if (path === '/admin/accounts') return <RequireStaff role="admin"><Accounts /></RequireStaff>
  if (path === '/admin/audit') return <RequireStaff role="admin"><AuditLog /></RequireStaff>
  if (path === '/admin/settings') return <RequireStaff role="admin"><Settings /></RequireStaff>
  if (path === '/admin/announcements') return <RequireStaff role="admin"><Announcements /></RequireStaff>

  // Technicians work only in the desktop app (2026-11-26): /tech and the old job, preview and QC links say so.
  if (path === '/tech' || path.startsWith('/tech/')) return <RequireStaff role="technician"><TechDesktopOnly /></RequireStaff>
  if (import.meta.env.DEV && path === '/dev/privacy') return <PrivacyPreview />
  // VNPay, MoMo and payOS bring the customer back here after paying (PAYMENT_RETURN_URL on the backend).
  if (path === '/payment/result') return <PaymentResult />
  // The password-reset email links here (FRONTEND_BASE_URL on the backend).
  if (path === '/reset-password') return <ResetPassword />
  const review = matchOrderRoute(path, 'review')
  if (review) return <OrderReview key={review} id={review} />
  const deposit = matchOrderRoute(path, 'deposit')
  if (deposit) return <Deposit key={deposit} id={deposit} />
  const finalPayment = matchOrderRoute(path, 'payment')
  if (finalPayment) return <Deposit key={`final-${finalPayment}`} id={finalPayment} final />
  const delivery = matchOrderRoute(path, 'delivery')
  if (delivery) return <Delivery key={delivery} id={delivery} />

  return <Landing />
}

export default function App() {
  useInterceptLinks()
  const auth = useAuthDialog()
  return <CrashBoundary><Suspense fallback={<PageLoader />}><Routes /></Suspense><ChatDock /><MaintenanceScreen /><PasswordChangeScreen />{auth ? <SignInDialog initialMode={auth.mode} next={auth.next} onClose={closeAuth} /> : <PhoneReminderDialog />}</CrashBoundary>
}
