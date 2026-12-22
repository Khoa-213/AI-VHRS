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
