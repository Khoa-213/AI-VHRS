import { useCallback, useRef, useState } from 'react'

/**
 * Runs saves one after another, in the order they were asked for, so an older request can never
 * overwrite a newer one. `pending` counts the saves still waiting or running. With `before`, every save first waits for
 * it (Create Order: the drawing of the sketch under way, which keeps the order locked on the server).
 */
export function useSaveQueue(before?: () => PromiseLike<unknown>) {
  const gate = useRef(before)
  gate.current = before
  const tail = useRef<PromiseLike<unknown>>(Promise.resolve())
  const [pending, setPending] = useState(0)

  const enqueue = useCallback(function <T>(job: () => PromiseLike<T>): PromiseLike<T> {
    setPending((n) => n + 1)
    const start = async () => {
      await gate.current?.()
      return job()
    }
    const run = tail.current.then(start, start)
    tail.current = run.then(
      () => setPending((n) => n - 1),
      () => setPending((n) => n - 1),
    )
    return run
  }, [])

  /** Resolves when everything asked for so far has been saved. */
  const idle = useCallback(() => tail.current, [])

  return { enqueue, idle, pending }
}
