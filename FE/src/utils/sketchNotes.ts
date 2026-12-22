import type { TFn } from '../i18n'

/** A note of the sketch engine as the screens show it: the codes that have a sentence are worded, the others are shown
 *  as received (the backend's own words). `AI_WORDS_MISSING` (2026-12-19): the AI's reading of the customer's photo has
 *  words the restoration lost. `TOO_MANY_STROKES` (2026-12-22): far more strokes than letters, the paper was traced too. */
const WORDED: Record<string, string> = {
  AI_WORDS_MISSING: 'co.restore.aiMissing',
  TOO_MANY_STROKES: 'co.restore.tooMany',
}

export const sketchNote = (t: TFn, note: string): string => (WORDED[note] ? t(WORDED[note]) : note)

/** Notes the customer is not shown (owner 2026-12-20): `UNCERTAIN_REGIONS` is the engine's reminder for the Staff to
 *  look over parts that match the photo less well; the customer can do nothing with it. Staff screens keep it. */
const STAFF_ONLY = new Set(['UNCERTAIN_REGIONS'])

export const customerNotes = (notes: string[]): string[] => notes.filter((n) => !STAFF_ONLY.has(n))
