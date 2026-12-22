import { useCallback } from 'react'
import { useLang, useT } from '../i18n'
import { statusReason } from '../utils/serverWords'

/** Words a reason the backend wrote (status change, delivery date, refund) in the language in use; typed words stay as typed. */
export function useReasonText(): (reason: string | null | undefined) => string {
  const t = useT()
  const lang = useLang()
  return useCallback((reason) => (reason ? statusReason(t, lang, reason) : ''), [t, lang])
}
