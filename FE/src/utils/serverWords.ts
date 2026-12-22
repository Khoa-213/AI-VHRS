import type { Lang, TFn } from '../i18n'

/**
 * Sentences the backend writes in Vietnamese and sends for the screen. In Vietnamese they are shown as sent; in English
 * and Japanese the known shapes are worded from the dictionaries, and anything else falls back to a general sentence,
 * so a page never mixes in a language that was not chosen.
 */

/** Configuration names quoted in a sentence (`GHN_TOKEN`, `ESMS_API_KEY` ...): technical identifiers, kept as they are. */
const envNames = (s: string): string[] => [...new Set(s.match(/\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g) ?? [])]

/** Why a run-time switch value cannot be chosen on this server (`why`, or the message of `409 SWITCH_NOT_AVAILABLE`). */
export function switchWhy(t: TFn, lang: Lang, why: string): string {
  if (lang === 'vi' || !why) return why
  if (why.startsWith('Không nhà cung cấp nào')) return t('rs.why.noProvider')
  const names = envNames(why)
  return names.length ? t('adm.switch.unavailableVars', { vars: names.join(', ') }) : t('adm.switch.unavailable')
}

/** The line under a run-time switch about the keys the server has (`note`). */
export function switchNote(t: TFn, lang: Lang, note: string): string {
  if (lang === 'vi' || !note) return note
  if (note.startsWith('Máy chủ chưa có khoá')) return t('rs.note.noKey')
  const have = /^Có khoá trên máy chủ: (.*?)\.(?: |$)/.exec(note)
  if (!have) return ''
  const lack = /Chưa có khoá: (.*?) \(/.exec(note)
  const first = have[1].startsWith('chưa có') ? t('rs.note.haveNone') : t('rs.note.have', { names: have[1] })
  return lack ? `${first} ${t('rs.note.lack', { names: lack[1] })}` : first
}

/** Brand names of the AI providers, as the backend names them in the consent sentence (`htr_hints.PROVIDER_LABEL`). */
const PROVIDER_LABEL: Record<string, string> = { gemini: 'Google (Gemini)', anthropic: 'Anthropic (Claude)' }

/**
 * The sentence under the "let the AI check the photo" box, which the customer agrees to. The backend writes it in
 * Vietnamese (`photo_ai.consent_text`); in English and Japanese the same four points are said from its providers.
 */
export function photoConsentText(t: TFn, lang: Lang, info: { consentText: string; providers: string[] }): string {
  if (lang === 'vi') return info.consentText
  const names = info.providers.map((p) => PROVIDER_LABEL[p] ?? p)
  const who = names.length === 0 ? t('co.ai.ct.anyAi') : names.length === 1 ? names[0]
    : t('co.ai.ct.or', { list: names.slice(0, -1).join(', '), last: names[names.length - 1] })
  const parts = [t('co.ai.ct.to', { who })]
  if (info.providers.includes('gemini')) parts.push(t('co.ai.ct.gemini'))
  if (info.providers.includes('anthropic')) parts.push(t('co.ai.ct.anthropic'))
  parts.push(t('co.ai.ct.result'))
  return parts.join(lang === 'ja' ? '' : ' ')
}
