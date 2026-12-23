import { allPages, api, newestFirst } from './api'
import type { Account } from './auth'

/** Admin only: internal accounts and the system audit trail (`/admin/*`). Admin has no access to orders, prices or production. */

export const ROLES = ['CUSTOMER', 'STAFF', 'TECHNICAL_STAFF', 'MANAGER', 'ADMIN'] as const
export type ApiRole = (typeof ROLES)[number]
/** Roles an Admin can create (BR-01: customers register themselves). */
export const INTERNAL_ROLES: ApiRole[] = ['STAFF', 'TECHNICAL_STAFF', 'MANAGER', 'ADMIN']

export const STATUSES = ['ACTIVE', 'LOCKED', 'DISABLED'] as const
export type AccountStatus = (typeof STATUSES)[number]

export interface AdminAccount {
  id: number
  email: string
  name: string
  phone: string | null
  role: string
  status: AccountStatus
  createdAt: string
  lastLoginAt: string | null
  /**
   * Signing in is refused until then because of wrong passwords (2026-11-30). Not the LOCKED status: it ends by itself, or
   * with `unlockLogin`. null = not locked.
   */
  loginLockedUntil: string | null
  /** Wrong passwords in a row since the last good sign-in. */
  failedLoginCount: number
  /** Devices signed in now. */
  activeSessions: number
}

/** `GET /admin/accounts` adds the state of the sign-in to the account. */
type RawAccount = Account & { login_locked_until?: string | null; failed_login_count?: number; active_sessions?: number }

const toAccount = (a: RawAccount): AdminAccount => ({
  id: a.id, email: a.email, name: a.full_name, phone: a.phone, role: a.role, status: a.status as AccountStatus, createdAt: a.created_at, lastLoginAt: a.last_login_at,
  loginLockedUntil: a.login_locked_until ?? null, failedLoginCount: a.failed_login_count ?? 0, activeSessions: a.active_sessions ?? 0,
})

export interface Paged<T> {
  items: T[]
  total: number
  page: number
  pageSize: number
}

interface RawPage<T> { items: T[]; total: number; page: number; page_size: number }

const query = (params: Record<string, string | number | undefined>) => {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') q.set(k, String(v))
  const s = q.toString()
  return s ? `?${s}` : ''
}

export async function listAccounts(f: { role?: string; status?: string; q?: string; loginLocked?: boolean; page?: number; pageSize?: number } = {}): Promise<Paged<AdminAccount>> {
  const r = await api<RawPage<RawAccount>>(`/admin/accounts${query({ role: f.role, status: f.status, q: f.q?.trim(), login_locked: f.loginLocked ? 'true' : undefined, page: f.page, page_size: f.pageSize })}`)
  return { items: r.items.map(toAccount), total: r.total, page: r.page, pageSize: r.page_size }
}

/** Every matching account, newest first (the backend pages them oldest first). */
export const allAccounts = async (f: { role?: string; status?: string; q?: string; loginLocked?: boolean } = {}): Promise<AdminAccount[]> =>
  newestFirst(await allPages((page) => listAccounts({ ...f, page, pageSize: 100 }), 100), (a) => a.createdAt)

/**
 * `POST /admin/accounts` (7z-16): the password may be left out, then the backend makes a readable one and returns it once
 * (`temporaryPassword`). Either way the person must change it at the first sign-in (`must_change_password`).
 */
export const createAccount = async (b: { email: string; password?: string; full_name: string; phone?: string; role: string }) => {
  const r = await api<Account & { temporary_password?: string | null }>('/admin/accounts', { method: 'POST', body: b })
  return { account: toAccount(r), temporaryPassword: r.temporary_password ?? null }
}

/**
 * Lock, unlock or change the role. The reason (up to 500 characters) goes into the audit log. An account that still holds
 * orders, production jobs or robots is refused with `409 ACCOUNT_HAS_OPEN_WORK` (`details: {orders?, jobs?, robots?}`, ids);
 * `force: true` with a reason applies the change anyway and records what was left behind.
 */
export const updateAccount = async (id: number, b: { status?: AccountStatus; role?: string; reason?: string; force?: boolean; full_name?: string; phone?: string | null }) =>
  toAccount(await api<Account>(`/admin/accounts/${id}`, { method: 'PATCH', body: b }))

// ---------- tools on one account (2026-11-30): the lock by wrong passwords, the signed-in devices, the password ----------

const why = (reason?: string) => (reason?.trim() ? { reason: reason.trim() } : {})

/** One tool of the account panel: does its call and gives the sentence to show when it worked ('' = nothing to say). */
export type AccountTool = () => Promise<string>

/** Whether `n` is a whole number inside a number switch's range (a missing bound does not limit). */
export const inSwitchRange = (n: number, min: number | null, max: number | null) =>
  Number.isInteger(n) && Math.min(n, min ?? n) === (min ?? n) && Math.max(n, max ?? n) === (max ?? n)

/** `POST /admin/accounts/{id}/unlock-login`: lifts the lock wrong passwords put on signing in. `409 LOGIN_NOT_LOCKED` when there is none. */
export const unlockLogin = async (id: number, reason?: string) =>
  toAccount(await api<RawAccount>(`/admin/accounts/${id}/unlock-login`, { method: 'POST', body: why(reason) }))

export interface AccountSession { createdAt: string; expiresAt: string; ip: string | null; userAgent: string | null }

/** `GET /admin/accounts/{id}/sessions`: the devices signed in now, newest first. */
export const accountSessions = async (id: number): Promise<AccountSession[]> =>
  (await api<{ created_at: string; expires_at: string; ip_address: string | null; user_agent: string | null }[]>(`/admin/accounts/${id}/sessions`))
    .map((s) => ({ createdAt: s.created_at, expiresAt: s.expires_at, ip: s.ip_address, userAgent: s.user_agent }))

/** `POST /admin/accounts/{id}/sessions/revoke`: signs the account out everywhere; the account itself is untouched. */
export const revokeSessions = async (id: number, reason?: string) =>
  (await api<{ revoked: number }>(`/admin/accounts/${id}/sessions/revoke`, { method: 'POST', body: why(reason) })).revoked

/** `POST /admin/accounts/{id}/password-reset-email`: the same e-mail "forgot password" sends. The Admin never sees the code. */
export const sendPasswordReset = async (id: number) =>
  toAccount(await api<RawAccount>(`/admin/accounts/${id}/password-reset-email`, { method: 'POST' }))

/**
 * `POST /admin/accounts/{id}/password`: a new password for an internal account. Needs the Admin's own password again and a
 * reason of 10 characters or more; the account is signed out everywhere and told by e-mail.
 */
export const setAccountPassword = async (id: number, newPassword: string, password: string, reason: string) =>
  toAccount(await api<RawAccount>(`/admin/accounts/${id}/password`, { method: 'POST', body: { new_password: newPassword, password, reason: reason.trim() } }))

// ---------- announcements (2026-11-30, third batch) ----------

export const ANNOUNCE_ROLES = ['CUSTOMER', 'STAFF', 'TECHNICAL_STAFF', 'MANAGER', 'ADMIN'] as const
export type AnnounceRole = (typeof ANNOUNCE_ROLES)[number]

export interface Announcement {
  id: number; sentAt: string; byName: string | null; title: string; body: string; roles: string[]; email: boolean; recipients: number
}

interface RawAnnouncement { id: number; sent_at: string; by_name: string | null; title: string | null; body: string | null; roles: string[] | null; email: boolean | null; recipients: number | null }

/** `GET /admin/announcements`: what was announced (newest first) and how many active accounts each role has. */
export const listAnnouncements = async (): Promise<{ sent: Announcement[]; audience: Record<string, number> }> => {
  const r = await api<{ sent: RawAnnouncement[]; audience: Record<string, number> }>('/admin/announcements')
  return {
    audience: r.audience ?? {},
    sent: (r.sent ?? []).map((a) => ({ id: a.id, sentAt: a.sent_at, byName: a.by_name, title: a.title ?? '', body: a.body ?? '', roles: a.roles ?? [], email: !!a.email, recipients: a.recipients ?? 0 })),
  }
}

/**
 * `POST /admin/announcements`: one message to every active account of the chosen roles, in the app and (when `email`) by
 * e-mail. The Admin's own password is typed again. Returns how many accounts it was written to.
 */
export const sendAnnouncement = async (b: { title: string; body: string; roles: string[]; email: boolean; password: string }) =>
  (await api<{ recipients: number }>('/admin/announcements', { method: 'POST', body: { ...b, title: b.title.trim(), body: b.body.trim() } })).recipients

// ---------- small system tools (2026-11-30) ----------

/** `POST /admin/rate-limits/reset`: forgets the per-address call counters (someone blocked by 429 by mistake). */
export const resetRateLimits = async (reason?: string) =>
  (await api<{ cleared: number }>('/admin/rate-limits/reset', { method: 'POST', body: why(reason) })).cleared

export interface MailTest { sent: boolean; mode: string; to: string; error: string | null }

/** `POST /admin/mail/test`: one test e-mail to the Admin's own address; `sent: false` with the mail server's words. */
export const sendTestMail = () => api<MailTest>('/admin/mail/test', { method: 'POST' })

export interface AuditEntry {
  id: number
  actorId: number | null
  action: string
  entityType: string | null
  entityId: number | null
  oldValue: Record<string, unknown> | null
  newValue: Record<string, unknown> | null
  reason: string | null
  createdAt: string
}

interface RawAudit {
  id: number; actor_id: number | null; action: string; entity_type: string | null; entity_id: number | null
  old_value: Record<string, unknown> | null; new_value: Record<string, unknown> | null; reason: string | null; created_at: string
}

export async function listAudit(f: { actorId?: number; action?: string; entityType?: string; entityId?: number; page?: number; pageSize?: number } = {}): Promise<Paged<AuditEntry>> {
  const r = await api<RawPage<RawAudit>>(
    `/admin/audit-logs${query({ actor_id: f.actorId, action: f.action?.trim(), entity_type: f.entityType?.trim(), entity_id: f.entityId, page: f.page, page_size: f.pageSize })}`,
  )
  return {
    items: r.items.map((x) => ({
      id: x.id, actorId: x.actor_id, action: x.action, entityType: x.entity_type, entityId: x.entity_id,
      oldValue: x.old_value, newValue: x.new_value, reason: x.reason, createdAt: x.created_at,
    })),
    total: r.total, page: r.page, pageSize: r.page_size,
  }
}

// ---------- background jobs (Phase 5a) ----------

export const BACKGROUND_JOBS = ['quotation_expiry', 'deposit_deadline', 'acceptance', 'stuck_orders', 'robot_watch', 'schedule_watch', 'email_retry', 'photo_purge', 'ai_chat_purge'] as const
export type BackgroundJob = (typeof BACKGROUND_JOBS)[number]

export interface JobsRun {
  ran: boolean
  reason: string | null
  /** Per job: counters, or `{ error }`. */
  results: Record<string, Record<string, unknown>>
  startedAt: string
  seconds: number
}

interface RawJobsRun { ran: boolean; reason?: string | null; results: Record<string, Record<string, unknown>>; started_at: string; seconds: number }

const toJobsRun = (r: RawJobsRun): JobsRun => ({ ran: r.ran, reason: r.reason ?? null, results: r.results ?? {}, startedAt: r.started_at, seconds: r.seconds })

/** `POST /admin/jobs/run`: runs the background jobs now (all, or only the given ones). */
export const runBackgroundJobs = async (only?: BackgroundJob[]) =>
  toJobsRun(await api<RawJobsRun>('/admin/jobs/run', { method: 'POST', body: { confirm: true, ...(only?.length ? { only } : {}) } }))

/** `GET /admin/jobs/last`: the latest run, or null when none ran yet. */
export const lastBackgroundRun = async () => {
  const r = await api<RawJobsRun | null>('/admin/jobs/last')
  return r ? toJobsRun(r) : null
}

// ---------- system settings, integrations, system dashboard (Phase 5b: UC-49, UC-50, UC-52) ----------

export type SettingValue = number | boolean | string | string[] | Record<string, number>

export interface SystemSetting {
  key: string
  /** Vietnamese label from the backend; screens show their own translation of `key` and keep this as a fallback. */
  label: string
  value: SettingValue
  /** True while no row exists yet and the code default applies. */
  isDefault: boolean
  /** What kind of value it is, from the backend, so that every setting gets an editor (2026-11-30). */
  type: 'int' | 'bool' | 'choice' | 'order_types' | 'fees' | null
  min: number | null
  max: number | null
  options: string[]
  updatedBy: number | null
  updatedAt: string | null
}

interface RawSetting {
  key: string; label: string; value: SettingValue; is_default: boolean; updated_by: number | null; updated_at: string | null
  type?: SystemSetting['type']; min?: number; max?: number; options?: string[]
}

const toSetting = (s: RawSetting): SystemSetting => ({
  key: s.key, label: s.label, value: s.value, isDefault: s.is_default, updatedBy: s.updated_by, updatedAt: s.updated_at,
  type: s.type ?? null, min: s.min ?? null, max: s.max ?? null, options: s.options ?? [],
})

export const listSettings = async () => (await api<RawSetting[]>('/admin/settings')).map(toSetting)

/** `PUT /admin/settings/{key}`. A wrong type or range comes back as `422 INVALID_SETTING` with the reason in the message. */
export const saveSetting = async (key: string, value: SettingValue, reason?: string) =>
  toSetting(await api<RawSetting>(`/admin/settings/${encodeURIComponent(key)}`, { method: 'PUT', body: { value, ...(reason?.trim() ? { reason: reason.trim() } : {}) } }))

// ---------- run-time switches (owner request 2026-11-30) ----------

/**
 * A mode or an on/off flag that used to be set only in the server's environment and that the Admin now changes here: the
 * payment and carrier modes, the SMS provider, the background jobs... Keys and endpoints stay on the server, so an option
 * the server has no keys for is `available: false` with the backend's reason.
 */
export type SwitchValue = boolean | string | number | null

export interface RuntimeSwitch {
  key: string
  /** Vietnamese label from the backend; the screen shows its own translation and keeps this as a fallback. */
  label: string
  kind: 'bool' | 'choice' | 'int' | 'text'
  /** Where the screen shows it: ops, security, otp, sms, carrier, payment, ai. */
  group: string
  options: { value: string; available: boolean; why: string | null }[]
  /** Of a number switch: the range the backend accepts, and its unit (seconds, minutes, days, times). */
  min: number | null
  max: number | null
  unit: string | null
  /** Of a text switch: its longest length, and a line from the backend about what the server has for it (never a key). */
  maxLength: number | null
  note: string | null
  /** The value in force (null: a text nobody set, e.g. a model name the server has none for). */
  value: SwitchValue
  /** What the server's own configuration says; it applies again when the Admin's value is dropped. */
  serverValue: SwitchValue
  overridden: boolean
  /** Real money or paid messages: changing it needs the Admin's password again and a reason of 10 characters or more. */
  sensitive: boolean
  updatedByName: string | null
  updatedAt: string | null
}

interface RawSwitch {
  key: string; label: string; kind: RuntimeSwitch['kind']; group?: string; options: { value: string; available: boolean; why: string | null }[]
  min?: number; max?: number; unit?: string | null; max_length?: number; note?: string | null
  value: SwitchValue; server_value: SwitchValue; overridden: boolean; sensitive: boolean
  updated_by_name: string | null; updated_at: string | null
}

const toSwitch = (s: RawSwitch): RuntimeSwitch => ({
  key: s.key, label: s.label, kind: s.kind, group: s.group ?? 'other', options: s.options ?? [], min: s.min ?? null, max: s.max ?? null, unit: s.unit ?? null,
  maxLength: s.max_length ?? null, note: s.note ?? null, value: s.value, serverValue: s.server_value,
  overridden: s.overridden, sensitive: s.sensitive, updatedByName: s.updated_by_name, updatedAt: s.updated_at,
})

const confirmation = (reason?: string, password?: string) => ({
  ...(reason?.trim() ? { reason: reason.trim() } : {}), ...(password ? { password } : {}),
})

export const listSwitches = async () => (await api<RawSwitch[]>('/admin/runtime-switches')).map(toSwitch)

/** `PUT /admin/runtime-switches/{key}`: in force at once. A sensitive switch needs `password` and `reason`. */
export const saveSwitch = async (key: string, value: Exclude<SwitchValue, null>, reason?: string, password?: string) =>
  toSwitch(await api<RawSwitch>(`/admin/runtime-switches/${encodeURIComponent(key)}`, { method: 'PUT', body: { value, ...confirmation(reason, password) } }))

/** `POST /admin/runtime-switches/{key}/reset`: the server's own configuration decides again. */
export const resetSwitch = async (key: string, reason?: string, password?: string) =>
  toSwitch(await api<RawSwitch>(`/admin/runtime-switches/${encodeURIComponent(key)}/reset`, { method: 'POST', body: confirmation(reason, password) }))

export interface Integration {
  name: string
  kind: string
  mode: string
  configured: boolean
  /** Only GHN can be switched here; the others are set by the server environment. */
  toggleable: boolean
  enabled: boolean
}

export const listIntegrations = () => api<Integration[]>('/admin/integrations')

export const toggleIntegration = (name: string, enabled: boolean, reason?: string) =>
  api<Integration>(`/admin/integrations/${encodeURIComponent(name)}`, { method: 'PUT', body: { enabled, ...(reason?.trim() ? { reason: reason.trim() } : {}) } })

export interface SystemDashboard {
  generatedAt: string
  databaseMs: number
  accounts: { byRole: Record<string, Record<string, number>>; newLast7Days: number; activeSessions: number }
  robots: { total: number; online: number; byStatus: Record<string, number> }
  integrations: Integration[]
  backgroundJobs: { enabled: boolean; intervalSeconds: number; lastRun: JobsRun | null }
  emailsFailedLast24h: number
  /** The Admin's maintenance switch: `off`, `customers` (customers are kept out) or `all` (everyone but the Admins). */
  maintenance: { mode: string; message: string | null }
}

interface RawDashboard {
  generated_at: string
  database_ms: number
  accounts: { by_role: Record<string, Record<string, number>>; new_last_7_days: number; active_sessions: number }
  robots: { total: number; online: number; by_status: Record<string, number> }
  integrations: Integration[]
  background_jobs: { enabled: boolean; interval_seconds: number; last_run: RawJobsRun | null }
  notifications: { emails_failed_last_24h: number }
  maintenance?: { mode: string; message: string | null }
}

export async function systemDashboard(): Promise<SystemDashboard> {
  const d = await api<RawDashboard>('/admin/dashboard')
  return {
    generatedAt: d.generated_at,
    databaseMs: d.database_ms,
    accounts: { byRole: d.accounts.by_role, newLast7Days: d.accounts.new_last_7_days, activeSessions: d.accounts.active_sessions },
    robots: { total: d.robots.total, online: d.robots.online, byStatus: d.robots.by_status },
    integrations: d.integrations,
    backgroundJobs: {
      enabled: d.background_jobs.enabled,
      intervalSeconds: d.background_jobs.interval_seconds,
      lastRun: d.background_jobs.last_run ? toJobsRun(d.background_jobs.last_run) : null,
    },
    emailsFailedLast24h: d.notifications.emails_failed_last_24h,
    maintenance: d.maintenance ?? { mode: 'off', message: null },
  }
}

// ---------- activity per day, from the audit log ----------

export interface DayCount { date: string; count: number }

const dayKey = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/**
 * Audit entries per local day for the last `days` days (today last), counted from `GET /admin/audit-logs`, which lists the
 * newest first: pages are read until one reaches back past the first day, up to `maxPages` of 100 entries. `truncated` is
 * true when the page limit stopped the count before the first day was reached.
 */
export async function auditActivity(days = 14, maxPages = 8): Promise<{ days: DayCount[]; truncated: boolean }> {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  start.setDate(start.getDate() - (days - 1))
  const buckets = new Map<string, number>()
  for (let i = 0; i < days; i++) {
    const d = new Date(start)
    d.setDate(start.getDate() + i)
    buckets.set(dayKey(d), 0)
  }
  let truncated = false
  for (let page = 1; page <= maxPages; page++) {
    const r = await listAudit({ page, pageSize: 100 })
    let reached = false
    for (const e of r.items) {
      const t = new Date(e.createdAt)
      if (t < start) { reached = true; continue }
      const k = dayKey(t)
      if (buckets.has(k)) buckets.set(k, (buckets.get(k) ?? 0) + 1)
    }
    if (reached || page * 100 >= r.total) break
    if (page === maxPages) truncated = true
  }
  return { days: [...buckets].map(([date, count]) => ({ date, count })), truncated }
}
