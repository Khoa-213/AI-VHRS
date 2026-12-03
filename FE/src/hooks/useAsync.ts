import { useCallback, useEffect, useRef, useState } from 'react'
import { readCache, writeCache } from './pageCache'

export interface Async<T> {
  data: T | null
  error: unknown
  /** True until the first answer (or error) arrives. */
  loading: boolean
  reload: () => Promise<void>
}

export interface AsyncOptions {
  /**
   * Name of this answer in the in-memory page cache (`pageCache.ts`), joined with `deps`. When set, a screen opened again
   * shows the last answer at once (`loading` false) and asks for a fresh one behind it. Give each different request its own
   * name; leave it out for data that must never be shown stale (payments, a form being edited).
   */
  cache?: string
}

/**
 * Runs `load` whenever `deps` change and, with `poll` (milliseconds, or a function of the latest data), keeps asking while the page is open.
 * A late answer for an older request is dropped. The previous data stays visible while it reloads.
 */
export function useAsync<T>(
  load: () => Promise<T>,
  deps: unknown[],
  poll?: number | ((data: T | null) => number | undefined),
  opts: AsyncOptions = {},
): Async<T> {
  const key = opts.cache ? `${opts.cache}|${JSON.stringify(deps)}` : null
  const keyRef = useRef(key)
  keyRef.current = key
  const [data, setData] = useState<T | null>(() => (key ? readCache<T>(key) ?? null : null))
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(() => !(key && readCache(key) !== undefined))
  const seq = useRef(0)
  const fn = useRef(load)
  fn.current = load

  const run = useCallback(async () => {
    const mine = ++seq.current
    try {
      const d = await fn.current()
      if (mine !== seq.current) return
      if (keyRef.current) writeCache(keyRef.current, d)
      setData(d)
      setError(null)
    } catch (e) {
      if (mine !== seq.current) return
      setError(e)
    } finally {
      if (mine === seq.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    const cached = keyRef.current ? readCache<T>(keyRef.current) : undefined
    if (cached !== undefined) {
      setData(cached)
      setLoading(false)
    } else setLoading(true)
    void run()
    return () => {
      seq.current++
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  const pollMs = typeof poll === 'function' ? poll(data) : poll
  useEffect(() => {
    if (!pollMs) return
    const h = window.setInterval(() => {
      if (document.visibilityState === 'visible') void run()
    }, pollMs)
    return () => window.clearInterval(h)
  }, [pollMs, run])

  return { data, error, loading, reload: run }
}
