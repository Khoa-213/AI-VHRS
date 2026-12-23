import type { TFn } from '../i18n'

/** A note of the sketch engine as the screens show it, in the language in use. `AI_WORDS_MISSING` (2026-12-19): the AI's reading of the customer's photo has
 *  words the restoration lost. `TOO_MANY_STROKES` (2026-12-22): far more strokes than letters, the paper was traced too. */
const WORDED: Record<string, string> = {
  AI_WORDS_MISSING: 'co.restore.aiMissing',
  TOO_MANY_STROKES: 'co.restore.tooMany',
  PAPER_EDGE_UNSURE: 'co.restore.note.PAPER_EDGE_UNSURE',
  LOW_RESOLUTION: 'co.restore.note.LOW_RESOLUTION',
  CUSTOMER_REGION_EDITS_APPLIED: 'co.restore.note.CUSTOMER_REGION_EDITS_APPLIED',
  CUSTOMER_REGION_EDITS_SKIPPED: 'co.restore.note.CUSTOMER_REGION_EDITS_SKIPPED',
  UNCERTAIN_REGIONS: 'co.restore.note.UNCERTAIN_REGIONS',
}

/** A code nobody worded yet gets a general line, never the raw code. */
export const sketchNote = (t: TFn, note: string): string => t(WORDED[note] ?? 'co.restore.note.other')

/** Notes the customer is not shown (owner 2026-12-20): `UNCERTAIN_REGIONS` is the engine's reminder for the Staff to
 *  look over parts that match the photo less well; the customer can do nothing with it. Staff screens keep it. */
const STAFF_ONLY = new Set(['UNCERTAIN_REGIONS'])

export const customerNotes = (notes: string[]): string[] => notes.filter((n) => !STAFF_ONLY.has(n))
