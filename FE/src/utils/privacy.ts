import type { Lang, TFn } from '../i18n'
import { AI_POLICY_BODY, AI_POLICY_TITLE, ORDER_POLICY_BODY, ORDER_POLICY_TITLE } from '../i18n/privacySource'

interface Policy { title: string | null; body: string; version: string }
interface AiPolicy extends Policy {
  sections: { title: string; body: string }[]
  providers: string[]
  retentionDays: number | null
}

const normalize = (text: string) => text.normalize('NFC').replace(/\s+/g, ' ').trim()

/** Split translated full text at its numbered headings, using the same shape as the API. */
export function policySections(body: string): { title: string; body: string }[] {
  return body.split(/\n\s*\n(?=\d+\. )/).map((block) => {
    const [title, ...paragraphs] = block.split('\n')
    return { title, body: paragraphs.join('\n').trim() }
  })
}

/** Match the actual published text before substituting a translation; never change the API's consent version. */
export function localizeAiPolicy<T extends AiPolicy>(policy: T, language: Lang, t: TFn): T & { language: Lang } {
  if (language === 'vi') return { ...policy, language }
  const days = policy.retentionDays ?? 90
  const providers = policy.providers.join(', ')
  const originalProviders = providers || 'chưa có nhà cung cấp nào được bật (trợ lý AI đang tắt)'
  const original = AI_POLICY_BODY.replace('{days}', String(days)).replace('{providers}', originalProviders)
  if (normalize(policy.body) !== normalize(original) || policy.title !== AI_POLICY_TITLE) {
    throw new Error('err.policyTranslation')
  }
  const body = t('oa.policy.document.body', { days, providers: providers || t('oa.policy.noProviders') })
  return { ...policy, language, title: t('oa.policy.document.title'), body, sections: policySections(body) }
}

export function localizeOrderPolicy<T extends Policy>(policy: T, language: Lang, t: TFn): T & { language: Lang } {
  if (language === 'vi') return { ...policy, language }
  if (normalize(policy.body) !== normalize(ORDER_POLICY_BODY)
    || (policy.title != null && policy.title !== ORDER_POLICY_TITLE)) throw new Error('err.policyTranslation')
  return { ...policy, language, title: t('ov.policy.document.title'), body: t('ov.policy.document.body') }
}
