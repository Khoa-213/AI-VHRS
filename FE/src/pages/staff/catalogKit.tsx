import { useState } from 'react'
import type { Job as JobFn } from '../../services/async'
import { useT } from '../../i18n'
import { errText, orderErrorKey } from '../../services/orders'

/** Shared pieces of the Manager catalog screens (Catalog.tsx, Materials.tsx). */

/** Runs a change with one busy flag and one error line for the whole tab. */
export function useRun(after: () => void) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const run = async (job: JobFn) => {
    if (busy) return false
    setBusy(true)
    setErr('')
    try {
      await job()
      after()
      return true
    } catch (e) {
      setErr(orderErrorKey(e))
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, err, run }
}

export function ErrorLine({ err }: { err: string }) {
  const t = useT()
  return err ? <p className="lg-error" role="alert">{errText(t, err)}</p> : null
}

export const intOnly = (v: string) => v.replace(/\D/g, '').slice(0, 10)
export const decOnly = (v: string) => v.replace(/[^\d.]/g, '').slice(0, 8)
