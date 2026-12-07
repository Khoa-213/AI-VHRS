import { useState } from 'react'
import type { Job as JobFn } from '../../services/async'
import { useT } from '../../i18n'
import { ApiError } from '../../services/api'
import { errText, orderErrorKey } from '../../services/orders'

/** Shared pieces of the Manager catalog screens (Catalog.tsx, Materials.tsx). */

/** Runs a change with one busy flag and one error line for the whole tab. `note`: the order codes a refusal names
    (`details.orders`, e.g. PAPER_SHEET_IN_USE), shown under the line. */
export function useRun(after: () => void) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [note, setNote] = useState('')
  const run = async (job: JobFn) => {
    if (busy) return false
    setBusy(true)
    setErr('')
    setNote('')
    try {
      await job()
      after()
      return true
    } catch (e) {
      setErr(orderErrorKey(e))
      setNote(refusedOrders(e))
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, err, note, run }
}

/** The order codes a refusal names (`details.orders`, e.g. PAPER_SHEET_IN_USE), joined for `ErrorLine`'s note; '' when none. */
export function refusedOrders(e: unknown): string {
  const orders = e instanceof ApiError && e.details && typeof e.details === 'object' ? (e.details as { orders?: unknown }).orders : null
  return Array.isArray(orders) ? orders.map(String).join(', ') : ''
}

export function ErrorLine({ err, note }: { err: string; note?: string }) {
  const t = useT()
  return err ? <p className="lg-error" role="alert">{errText(t, err)}{note && <><br /><small>{t('mg.err.orders', { codes: note })}</small></>}</p> : null
}

export const intOnly = (v: string) => v.replace(/\D/g, '').slice(0, 10)
export const decOnly = (v: string) => v.replace(/[^\d.]/g, '').slice(0, 8)
