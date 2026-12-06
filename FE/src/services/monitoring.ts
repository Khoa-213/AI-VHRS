/**
 * Error reports to Sentry (2026-12-06). On only when `VITE_SENTRY_DSN` is set; without it nothing is loaded or sent, which
 * is the case on every developer machine and in the browser checks. The SDK is fetched after the first render, so it is
 * not in the first download; an error caught before it arrives is kept and sent once it is ready.
 *
 * What leaves the browser: the error, its stack, the page path and the browser. Not sent: cookies, headers, IP address,
 * query strings (the password-reset link carries its token there), session replays, performance traces.
 * Release and environment come from Vercel's system variables (`VITE_VERCEL_GIT_COMMIT_SHA`, `VITE_VERCEL_ENV`).
 */
import type { Breadcrumb, ErrorEvent } from '@sentry/react'

type Sentry = typeof import('./sentryClient')

const env = import.meta.env as Record<string, string | undefined>
const DSN = env.VITE_SENTRY_DSN?.trim() ?? ''

let sentry: Sentry | null = null
const early: unknown[] = []

/** The address without its query string or fragment. */
const bare = (url: unknown): unknown => (typeof url === 'string' ? url.split(/[?#]/)[0] : url)

function scrubEvent(event: ErrorEvent): ErrorEvent {
  if (event.request) {
    event.request.url = bare(event.request.url) as string | undefined
    delete event.request.query_string
    delete event.request.cookies
    delete event.request.headers
  }
  return event
}

function scrubBreadcrumb(crumb: Breadcrumb): Breadcrumb {
  if (crumb.data) {
    for (const k of ['url', 'from', 'to']) if (k in crumb.data) crumb.data[k] = bare(crumb.data[k])
  }
  return crumb
}

/** Called once from `main.tsx`. */
export function startMonitoring(): void {
  if (!DSN) return
  import('./sentryClient')
    .then((S) => {
      S.init({
        dsn: DSN,
        environment: env.VITE_VERCEL_ENV || (import.meta.env.DEV ? 'development' : 'production'),
        release: env.VITE_VERCEL_GIT_COMMIT_SHA || undefined,
        // SDK 11 collects most of these by default: switch each one off.
        dataCollection: {
          userInfo: false,
          cookies: false,
          httpHeaders: false,
          httpBodies: [],
          urlQueryParams: false,
          stackFrameVariables: false,
        },
        beforeSend: scrubEvent,
        beforeBreadcrumb: scrubBreadcrumb,
      })
      sentry = S
      for (const e of early.splice(0)) S.captureException(e)
    })
    .catch(() => {
      // The SDK could not be fetched (offline, blocked): the app works the same without it.
    })
}

/** Sends an error the app caught itself (the crash screen's boundary). Does nothing when monitoring is off. */
export function reportError(error: unknown, componentStack?: string | null): void {
  if (!DSN) return
  if (!sentry) {
    early.push(error)
    return
  }
  sentry.captureException(error, componentStack ? { contexts: { react: { componentStack } } } : undefined)
}
