/** Web client id of the project (same one as `GOOGLE_CLIENT` on the backend). Without it the Google button is not shown. */
export const GOOGLE_CLIENT_ID = (import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined)?.trim() ?? ''

/**
 * Call on sign out (Google's own advice): Google records that this browser signed out, so the next sign-in shows the account
 * choice again instead of trying to reuse the last one silently. Does nothing when Google's script was never loaded.
 */
export function googleSignedOut() {
  const g = (window as unknown as { google?: { accounts?: { id?: { disableAutoSelect?: () => void } } } }).google
  g?.accounts?.id?.disableAutoSelect?.()
}
