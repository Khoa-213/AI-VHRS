/**
 * Answers already shown on a screen, kept in memory for this tab only (speed review 2026-12-03). Going back to a screen
 * shows them at once while the fresh answer is asked for. Nothing is written to the browser's storage, and the whole cache
 * is dropped when the person signs out or another account signs in, so no one sees another person's data.
 */
const MAX = 120
const cache = new Map<string, unknown>()

export function readCache<T>(key: string): T | undefined {
  if (!cache.has(key)) return undefined
  const v = cache.get(key) as T
  // Most recently used last, so the oldest entry is the one dropped.
  cache.delete(key)
  cache.set(key, v)
  return v
}

export function writeCache(key: string, value: unknown) {
  cache.delete(key)
  cache.set(key, value)
  if (cache.size > MAX) cache.delete(cache.keys().next().value as string)
}

export function clearPageCache() {
  cache.clear()
}
