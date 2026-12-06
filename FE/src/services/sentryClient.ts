// Only what `monitoring.ts` uses, so the lazily loaded chunk leaves out tracing, replay and the rest of the SDK.
export { captureException, init } from '@sentry/react'
