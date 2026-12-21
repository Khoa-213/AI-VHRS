import { useMemo, useSyncExternalStore } from 'react'
import type { Order, Profile, OrderStatus, User } from '../types'
import { clearPageCache } from '../hooks/pageCache'
import { googleSignedOut } from '../services/google'
import { getTokens, onMaintenanceMode, onPasswordChangeRequired, onSessionExpired } from '../services/api'
import { apiGoogleLogin, apiLogin, apiLogout, apiMe, apiUpdateMe, apiVerifyPhone, apiVerifyPhoneFirebase, type PhoneReminder, type SignedIn } from '../services/auth'

/**
 * App state in small subscribable stores. The signed-in user comes from the
 * backend (services/auth.ts); the customer's orders come from the API
 * (services/orders.ts). The orders kept here belong to legacy prototype modules; active workshop and technician routes use API services.
 */

const KEYS = {
  orders: 'aivhrs-orders',
  profiles: 'aivhrs-profiles',
  user: 'aivhrs-user',
} as const

function read<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : null
  } catch {
    return null
  }
}

function write(key: string, value: unknown) {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    /* storage full or blocked: keep working in memory */
  }
}

function createStore<T>(init: () => T, persist: (v: T) => void) {
  let value = init()
  const subs = new Set<() => void>()
  return {
    get: () => value,
    set(next: T) {
      value = next
      persist(next)
      subs.forEach((s) => s())
    },
    subscribe(cb: () => void) {
      subs.add(cb)
      return () => {
        subs.delete(cb)
      }
    },
  }
}

/** Ids of the sample orders the prototype used to seed. */
const SAMPLE_IDS = ['VH-4821', 'VH-4710', 'VH-4532']

// ---------- stores ----------

const ordersStore = createStore<Order[]>(
  () => {
    // Browsers that ran the prototype still hold its sample orders and flags: drop them once.
    try {
      localStorage.removeItem('aivhrs-prototype')
      localStorage.removeItem('aivhrs-staff-demos')
    } catch {
      // Storage blocked: nothing to clean.
    }
    const saved = read<Order[]>(KEYS.orders)
    return Array.isArray(saved) ? saved.filter((o) => !SAMPLE_IDS.includes(o.id)) : []
  },
  (orders) => {
    try {
      localStorage.setItem(KEYS.orders, JSON.stringify(orders.slice(0, 30)))
    } catch {
      // Uploaded photos are big. Drop the images and keep the orders.
      const slim = orders.slice(0, 10).map((o) => ({
        ...o,
        spec: { ...o.spec, img: null },
        qc: o.qc ? { ...o.qc, photos: [] } : undefined,
      }))
      write(KEYS.orders, slim)
    }
  },
)

const profilesStore = createStore<Record<string, Partial<Profile>>>(
  () => read<Record<string, Partial<Profile>>>(KEYS.profiles) ?? {},
  (p) => write(KEYS.profiles, p),
)

/** Cached copy of the signed-in account. Only trusted while API tokens exist; refreshed by `startSession`. */
const userStore = createStore<User | null>(
  () => (getTokens() ? read<User>(KEYS.user) : null),
  (u) => write(KEYS.user, u),
)
// Screens cached for speed (`hooks/pageCache.ts`) belong to the account that saw them: drop them when it signs out or
// another account signs in.
const owner = (u: User | null) => (u ? `${u.id ?? ''}|${u.email ?? ''}|${u.apiRole ?? u.role}` : null)
let cachedFor = owner(userStore.get())
userStore.subscribe(() => {
  const id = owner(userStore.get())
  if (id !== cachedFor) clearPageCache()
  cachedFor = id
})

/** True after the refresh token was rejected, until the next sign-in. The login page explains it. */
const expiredStore = createStore<boolean>(
  () => {
    try {
      return sessionStorage.getItem('aivhrs-expired') === '1'
    } catch {
      return false
    }
  },
  (v) => {
    try {
      if (v) sessionStorage.setItem('aivhrs-expired', '1')
      else sessionStorage.removeItem('aivhrs-expired')
    } catch {
      // The notice just will not survive a reload.
    }
  },
)

/**
 * Set when the backend refused a call with 503 MAINTENANCE (the Admin put the system in maintenance and this account is
 * kept out): the Admin's own words, or '' for the default sentence. null = not in maintenance. Not kept: a reload asks again.
 */
const maintenanceStore = createStore<string | null>(() => null, () => undefined)

/** The account must choose its own password before anything else (7z-16, PASSWORD_CHANGE_REQUIRED). Not kept: `GET /me` says it again. */
const passwordChangeStore = createStore<boolean>(() => false, () => undefined)

/** The reminder of the last sign-in (add or verify the phone number), until it is answered or put off. Not kept. */
const reminderStore = createStore<PhoneReminder | null>(() => null, () => undefined)

// ---------- hooks ----------

export const useOrders = () => useSyncExternalStore(ordersStore.subscribe, ordersStore.get)
export const useUser = () => useSyncExternalStore(userStore.subscribe, userStore.get)
export const useSessionExpired = () => useSyncExternalStore(expiredStore.subscribe, expiredStore.get)
export const useMaintenance = () => useSyncExternalStore(maintenanceStore.subscribe, maintenanceStore.get)
export const clearMaintenance = () => maintenanceStore.set(null)
export const useMustChangePassword = () => useSyncExternalStore(passwordChangeStore.subscribe, passwordChangeStore.get)
export const passwordChanged = () => passwordChangeStore.set(false)
export const usePhoneReminder = () => useSyncExternalStore(reminderStore.subscribe, reminderStore.get)
/** Profile of the signed-in user. Missing fields fall back to the account name. */
export function useProfile(): Profile {
  const all = useSyncExternalStore(profilesStore.subscribe, profilesStore.get)
  const user = useUser()
  return useMemo(() => {
    const p = (user && all[profileKey(user)]) || {}
    // Name, email and phone come from the backend account; the rest is kept on this device.
    return {
      fullName: user?.name ?? '',
      email: user?.email ?? '',
      phone: user?.phone ?? '',
      address: p.address ?? '',
      bio: p.bio ?? '',
      avatar: p.avatar ?? null,
      payMethod: p.payMethod ?? null,
    }
  }, [all, user])
}


/** Orders staff can work on: pending, accepted and rejected. */
export function useStaffQueue(): Order[] {
  const orders = useOrders()
  return useMemo(() => orders.filter((o) => ['Pending', 'Accepted', 'Rejected'].includes(o.status)), [orders])
}

/** Every order staff care about: those past the sketch step. */
export function useAllStaffOrders(): Order[] {
  const orders = useOrders()
  return useMemo(() => orders.filter((o) => o.status !== 'Sketching'), [orders])
}

/** The order for an id, or null when there is none. */
export function useOrder(id: string | null): Order | null {
  const orders = useOrders()
  return orders.find((o) => o.id === id) ?? null
}

// ---------- actions ----------

/** Signs in against the backend. Throws an `ApiError` (see `authErrorKey`). */
export async function signInWithPassword(email: string, password: string): Promise<User> {
  return enter(await apiLogin(email.trim(), password))
}

function enter({ user, reminder }: SignedIn): User {
  expiredStore.set(false)
  userStore.set(user)
  reminderStore.set(reminder)
  return user
}

/** "Later", or the reminder was dealt with. It stays in the notification bell. */
export const dismissPhoneReminder = () => reminderStore.set(null)

/** Signs in with a Google ID token (customers). Throws an `ApiError`. */
export async function signInWithGoogle(idToken: string): Promise<User> {
  return enter(await apiGoogleLogin(idToken))
}

/** Signs out here at once and revokes the session on the server in the background. */
export function signOut() {
  void apiLogout()
  googleSignedOut()
  maintenanceStore.set(null)
  passwordChangeStore.set(false)
  reminderStore.set(null)
  userStore.set(null)
}

/**
 * Checks the saved session against `GET /me` when the app starts, so a
 * changed name or role shows up and a revoked session ends.
 */
export function startSession() {
  onSessionExpired(() => {
    userStore.set(null)
    expiredStore.set(true)
  })
  onMaintenanceMode((note) => maintenanceStore.set(note ?? ''))
  onPasswordChangeRequired(() => passwordChangeStore.set(true))
  if (!getTokens()) {
    if (userStore.get()) userStore.set(null)
    return
  }
  apiMe()
    .then((u) => userStore.set(u))
    .catch(() => {
      // Offline or waking server: keep the cached user. A rejected session already signed out.
    })
}

export function updateOrder(id: string, patch: Partial<Order>) {
  ordersStore.set(ordersStore.get().map((o) => (o.id === id ? { ...o, ...patch } : o)))
}

export function saveStaffOrder(order: Order) {
  updateOrder(order.id, order)
}

export function setStatus(id: string, status: OrderStatus, patch: Partial<Order> = {}) {
  updateOrder(id, { ...patch, status })
}

// ---------- profile ----------

const profileKey = (u: User) => u.email ?? u.name

/** Fields kept on this device only (address, bio, picture, payment method). */
export function updateProfile(patch: Partial<Omit<Profile, 'fullName' | 'email' | 'phone'>>) {
  const u = userStore.get()
  if (!u) return
  const all = profilesStore.get()
  const key = profileKey(u)
  profilesStore.set({ ...all, [key]: { ...all[key], ...patch } })
}

/** Name and phone live on the backend account (`PATCH /me`). Throws an `ApiError`. */
export async function saveAccount(patch: { fullName?: string; phone?: string | null }) {
  const u = await apiUpdateMe({
    ...(patch.fullName !== undefined ? { full_name: patch.fullName } : {}),
    ...(patch.phone !== undefined ? { phone: patch.phone } : {}),
  })
  userStore.set(u)
  return u
}

/** Confirms the SMS code for the account's number (`POST /me/phone/verify`). Throws an `ApiError`. */
export async function verifyPhone(code: string) {
  const u = await apiVerifyPhone(code)
  userStore.set(u)
  return u
}

/** The same with a Firebase phone sign-in as the proof (`POST /me/phone/verify-firebase`). Throws an `ApiError`. */
export async function verifyPhoneFirebase(idToken: string) {
  const u = await apiVerifyPhoneFirebase(idToken)
  userStore.set(u)
  return u
}
