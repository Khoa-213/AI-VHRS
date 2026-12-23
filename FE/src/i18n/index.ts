import { useCallback, useSyncExternalStore } from 'react'
import { en, type Key } from './en'

export type Lang = 'en' | 'ja' | 'vi'

export const LANGS: { id: Lang; code: string; name: string; locale: string }[] = [
  { id: 'en', code: 'EN', name: 'English', locale: 'en-GB' },
  { id: 'ja', code: 'JA', name: '日本語', locale: 'ja-JP' },
  { id: 'vi', code: 'VI', name: 'Tiếng Việt', locale: 'vi-VN' },
]

/**
 * English is the source and the fallback, so it is always here. Japanese and Vietnamese are fetched only when chosen
 * (speed review 2026-12-03: the three dictionaries were most of the first download).
 */
const DICT: Partial<Record<Lang, Record<string, string>>> & { en: Record<string, string> } = { en }
const loading: Partial<Record<Lang, Promise<void>>> = {}

/** Fetches a language's dictionary once. `main.tsx` waits for the saved language before the first render. */
export function loadLang(l: Lang): Promise<void> {
  if (DICT[l]) return Promise.resolve()
  loading[l] ??= (l === 'ja' ? import('./ja').then((m) => m.ja) : import('./vi').then((m) => m.vi))
    .then((d) => { DICT[l] = d })
    .catch(() => { delete loading[l] })
  return loading[l]!
}
const KEY = 'aivhrs-lang'
const listeners = new Set<() => void>()

function read(): Lang {
  try {
    const v = localStorage.getItem(KEY)
    if (v === 'en' || v === 'ja' || v === 'vi') return v
  } catch {
    // Storage blocked: fall through to the browser language.
  }
  const nav = typeof navigator !== 'undefined' ? navigator.language.slice(0, 2) : 'en'
  return nav === 'ja' || nav === 'vi' ? nav : 'en'
}

let lang: Lang = read()
document.documentElement.lang = lang

export function setLang(next: Lang) {
  // The words of the new language arrive first, then everything switches at once.
  void loadLang(next).then(() => applyLang(next))
}

function applyLang(next: Lang) {
  lang = next
  document.documentElement.lang = next
  try {
    localStorage.setItem(KEY, next)
  } catch {
    // The choice lasts for this visit only.
  }
  listeners.forEach((l) => l())
}

const subscribe = (cb: () => void) => {
  listeners.add(cb)
  return () => {
    listeners.delete(cb)
  }
}

/** The language chosen when the page opened (read before `loadLang` in `main.tsx`). */
export const currentLang = (): Lang => lang

export const useLang = (): Lang => useSyncExternalStore(subscribe, () => lang)

export type TFn = (key: Key | (string & {}), vars?: Record<string, string | number>) => string

/** Translator for the current language. Unknown keys fall back to English, then to the key itself. */
export function useT(): TFn {
  const l = useLang()
  return useCallback<TFn>(
    (key, vars) => {
      let s = DICT[l]?.[key] ?? DICT.en[key] ?? key
      if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v))
      return s
    },
    [l],
  )
}

/** BCP 47 locale for dates and numbers in the current language. */
export function useLocale(): string {
  const l = useLang()
  return LANGS.find((x) => x.id === l)!.locale
}

const SEP = /( · | × )/

/** A test tag in front (`[TEST 14/12] `) and the measures at the end (`80 gsm`, `A4`, `0.7 mm`) are kept as they are. */
const NAME_PARTS = /^(\[[^\]]*\]\s*)?(.+?)((?:\s+(?:\d+(?:[.,]\d+)?\s*(?:gsm|mm)|[ABC]\d{1,2}))*)$/

function translateOne(s: string, d: Record<string, string>): string {
  const whole = d['n.' + s]
  if (whole) return whole
  const m = NAME_PARTS.exec(s)
  if (m && (m[1] || m[3])) {
    const stem = d['n.' + m[2]]
    if (stem) return `${m[1] ?? ''}${stem}${m[3]}`
  }
  return s
}

/**
 * Catalog names are what the Manager typed, in Vietnamese or English (paper, pen, ink, template). Every language,
 * English included, looks the name up in its dictionary (`n.<name as stored>`), whole or without its measures.
 */
function translateName(s: string, l: Lang): string {
  const d = DICT[l] ?? DICT.en
  if (!SEP.test(s)) return translateOne(s, d)
  return s
    .split(SEP)
    .map((part) => (part === ' · ' || part === ' × ' ? part : translateOne(part, d)))
    .join('')
}

/** Translates catalog names (paper, ink, order titles ...). Unknown text is returned as is. */
export function useTn(): (s: string) => string {
  const l = useLang()
  return useCallback((s: string) => translateName(s, l), [l])
}
