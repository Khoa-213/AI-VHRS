import type { PriceList } from '../../services/manage'

/**
 * The price list as it is edited: the backend's checks (`domain/pricing_config_rules.py`) so the screen can say why a
 * draft cannot be saved, and its formula (`services/pricing.py`) for the sample order. The backend stays the authority.
 */
export const FIELDS = {
  uOt1: 'u_ot1', uOt2: 'u_ot2', uOt3: 'u_ot3', wMin: 'w_min', sOt1: 's_ot1', sOt2: 's_ot2', sOt3: 's_ot3',
  kSimple: 'k_simple', kMedium: 'k_medium', kComplex: 'k_complex', minDepositPct: 'p_min_pct',
  adjustThresholdPct: 'adjust_threshold_pct', canvasMmPerChar: 'canvas_mm_per_char',
} as const
export type Field = keyof typeof FIELDS
export const FIELD_KEYS = Object.keys(FIELDS) as Field[]
export const MONEY: readonly Field[] = ['uOt1', 'uOt2', 'uOt3', 'wMin', 'sOt1', 'sOt2', 'sOt3']

export interface TierDraft { minQty: string; pct: string }
export type Values = Record<Field, string>
export const valuesOf = (p: PriceList) => Object.fromEntries(FIELD_KEYS.map((k) => [k, String(p[k])])) as Values
export const tiersOf = (p: PriceList): TierDraft[] => p.tiers.map((x) => ({ minQty: String(x.minQty), pct: String(x.pct) }))

/** Rows left completely empty are not sent. */
const filled = (tiers: TierDraft[]) => tiers.filter((x) => x.minQty || x.pct)
export const tierBody = (tiers: TierDraft[]) => filled(tiers).map((x) => ({ min_qty: Number(x.minQty), pct: Number(x.pct) }))

/** What the backend would refuse, as a translation key; null when the draft can be saved. */
export function priceProblem(v: Values, tiers: TierDraft[]): string | null {
  if (FIELD_KEYS.some((k) => v[k] === '' || !Number.isFinite(Number(v[k])))) return 'mg.p.err.empty'
  if (MONEY.some((k) => Number(v[k]) % 100 !== 0)) return 'mg.p.err.money'
  const [ks, km, kc] = [v.kSimple, v.kMedium, v.kComplex].map(Number)
  if (!(0 < ks && ks <= km && km <= kc)) return 'mg.p.err.k'
  if (!(Number(v.minDepositPct) > 0 && Number(v.minDepositPct) <= 100)) return 'mg.p.err.deposit'
  if (Number(v.adjustThresholdPct) > 100) return 'mg.p.err.threshold'
  if (!(Number(v.canvasMmPerChar) > 0)) return 'mg.p.err.canvas'
  const rows = filled(tiers)
  if (rows.some((x) => !x.minQty || !x.pct)) return 'mg.p.err.tierPair'
  const sorted = tierBody(rows).sort((a, b) => a.min_qty - b.min_qty)
  if (sorted.some((x) => x.min_qty < 2)) return 'mg.p.err.tierMin'
  if (new Set(sorted.map((x) => x.min_qty)).size !== sorted.length) return 'mg.p.err.tierDup'
  if (sorted.some((x) => !(x.pct >= 0 && x.pct < 100))) return 'mg.p.err.tierPct'
  if (sorted.some((x, i) => i > 0 && x.pct < sorted[i - 1].pct)) return 'mg.p.err.tierOrder'
  return null
}

export interface Sample { type: '1' | '2' | '3'; complexity: 'Simple' | 'Medium' | 'Complex'; chars: string; qty: string; materials: string }

/** Write = max(W_min, N × u) × K; total = setup + Q × (materials + Write) × (1 − d), to 100 ₫; the deposit rounds up. */
export function quote(v: Values, tiers: TierDraft[], s: Sample) {
  const n = (x: string) => Number(x) || 0
  const qty = Math.max(1, n(s.qty))
  const write = Math.max(n(v.wMin), n(s.chars) * n(v[`uOt${s.type}`])) * n(v[`k${s.complexity}`])
  const discount = tierBody(tiers).sort((a, b) => a.min_qty - b.min_qty).reduce((d, x) => (x.min_qty && qty >= x.min_qty ? x.pct : d), 0)
  const setup = n(v[`sOt${s.type}`])
  const total = Math.round((setup + (qty * (n(s.materials) + write) * (100 - discount)) / 100) / 100) * 100
  const deposit = Math.ceil((total * n(v.minDepositPct)) / 10000 - 1e-9) * 100
  return { write: Math.round(write / 100) * 100, discount, setup, total, deposit }
}
