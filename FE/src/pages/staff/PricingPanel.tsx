import { useState, type ReactNode } from 'react'
import { Plus, X } from '@phosphor-icons/react'
import { useAsync } from '../../hooks/useAsync'
import { useLocale, useT } from '../../i18n'
import { priceVersions, savePrice, type PriceList } from '../../services/manage'
import { orderErrorKey } from '../../services/orders'
import { fmt } from '../../utils/format'
import { ErrorLine, decOnly, intOnly, useRun } from './catalogKit'
import { ReasonPicks } from './managerKit'
import { FIELDS, FIELD_KEYS, MONEY, priceProblem, quote, tierBody, tiersOf, valuesOf, type Field, type Sample, type TierDraft, type Values } from './priceRules'
import './pricing.css'

const TYPES = ['1', '2', '3'] as const
const LEVELS = ['Simple', 'Medium', 'Complex'] as const
const REASONS = ['mg.p.reason.cost', 'mg.p.reason.labour', 'mg.p.reason.promo']

/** Manager only: the price list in four groups, a sample order priced with the draft, and the versions. */
export default function PricingPanel() {
  const t = useT()
  const list = useAsync(priceVersions, [], undefined, { cache: 'mgr-price-versions' })
  const versions = list.data ?? []
  const cur = versions.find((v) => v.active) ?? versions[0]
  if (!cur) {
    // Loading, failed, or no version yet: say which, never an empty box.
    return (
      <section className="wk-block">
        {list.error ? <ErrorLine err={orderErrorKey(list.error)} />
          : list.loading ? <p className="sd-sub" role="status">{t('co.loading')}</p>
          : <p className="sd-sub">{t('mg.p.none')}</p>}
      </section>
    )
  }
  // A new version starts a fresh draft.
  return <Editor key={cur.version} cur={cur} versions={versions} reload={() => void list.reload()} />
}

function Editor({ cur, versions, reload }: { cur: PriceList; versions: PriceList[]; reload: () => void }) {
  const t = useT()
  const locale = useLocale()
  const [edit, setEdit] = useState<Partial<Values>>({})
  const [editTiers, setTiers] = useState<TierDraft[] | null>(null)
  const [note, setNote] = useState('')
  const { busy, err, run } = useRun(reload)

  const base = valuesOf(cur)
  const values: Values = { ...base, ...edit }
  const tiers = editTiers ?? tiersOf(cur)
  const changed = (k: Field) => values[k] === '' || Number(values[k]) !== cur[k]
  const tiersChanged = JSON.stringify(tierBody(tiers)) !== JSON.stringify(tierBody(tiersOf(cur)))
  const count = FIELD_KEYS.filter(changed).length + (tiersChanged ? 1 : 0)
  const problem = priceProblem(values, tiers)

  const discard = () => { setEdit({}); setTiers(null); setNote('') }
  const save = () => {
    const body: Record<string, unknown> = {}
    for (const k of FIELD_KEYS) if (changed(k)) body[FIELDS[k]] = Number(values[k])
    if (tiersChanged) body.discount_tiers = tierBody(tiers)
    if (note.trim()) body.note = note.trim()
    void run(() => savePrice(body))
  }

  const num = (k: Field, unit: string, label: string) => (
    <div className="pl-num">
      <span className={`pl-box${changed(k) ? ' chg' : ''}`}>
        <input
          inputMode="decimal" aria-label={label} value={values[k]}
          onChange={(e) => setEdit({ ...edit, [k]: MONEY.includes(k) ? intOnly(e.target.value) : decOnly(e.target.value) })}
        />
        <i aria-hidden>{unit}</i>
      </span>
      {changed(k) && <small className="pl-was">{t('mg.p.was', { v: base[k] })}</small>}
    </div>
  )
  const field = (k: Field, unit: string, label: string, hint?: string) => (
    <div className="pl-field">
      <b>{t(label)}</b>
      {num(k, unit, t(label))}
      {hint && <small>{t(hint)}</small>}
    </div>
  )
  const setTier = (i: number, patch: Partial<TierDraft>) => setTiers(tiers.map((x, j) => (j === i ? { ...x, ...patch } : x)))
  /** "10 to 49 copies": up to the next higher level. */
  const range = (x: TierDraft) => {
    if (!x.minQty) return ''
    const next = Math.min(...tiers.map((y) => Number(y.minQty)).filter((q) => q > Number(x.minQty)))
    return Number.isFinite(next) ? t('mg.p.tierRange', { from: x.minQty, to: next - 1 }) : t('mg.p.tierOpen', { from: x.minQty })
  }

  return (
    <div className="pl">
      <p className="pl-current">{t('mg.p.current', { v: cur.version })}</p>
      <ErrorLine err={err} />
      <div className="pl-layout">
        <div className="pl-col">
          <Group heading="mg.p.byType" sub="mg.p.byTypeSub">
            <div className="pl-table-wrap">
              <div className="pl-table">
                <span />
                {TYPES.map((x) => <b key={x}>{t(`mg.p.type${x}`)}</b>)}
                <span className="pl-row">{t('mg.p.perChar')}</span>
                {TYPES.map((x) => <div key={x}>{num(`uOt${x}`, '₫', t(`mg.p.uOt${x}`))}</div>)}
                <span className="pl-row">{t('mg.p.setupFee')}</span>
                {TYPES.map((x) => <div key={x}>{num(`sOt${x}`, '₫', t(`mg.p.sOt${x}`))}</div>)}
              </div>
            </div>
            <div className="pl-fields pl-split">{field('wMin', '₫', 'mg.p.wMin', 'mg.p.wMinHint')}</div>
          </Group>

          <Group heading="mg.p.cxTitle" sub="mg.p.cxSub">
            <div className="pl-fields">{LEVELS.map((x) => <div key={x}>{field(`k${x}`, '×', `mg.p.k${x}`)}</div>)}</div>
            <div className="pl-fields pl-split">{field('canvasMmPerChar', 'mm', 'mg.p.canvas', 'mg.p.canvasHint')}</div>
          </Group>

          <Group heading="mg.p.tiers" sub="mg.p.tiersSub">
            {tiers.length > 0 && (
              <div className="pl-tier pl-tier-head" aria-hidden>
                <span>{t('mg.p.tierQty')}</span><span>{t('mg.p.tierPct')}</span><span>{t('mg.p.tierFor')}</span><span />
              </div>
            )}
            {tiers.map((x, i) => (
              <div key={i} className="pl-tier">
                <input className="vh-input" inputMode="numeric" aria-label={t('mg.p.tierQty')} value={x.minQty} onChange={(e) => setTier(i, { minQty: intOnly(e.target.value) })} />
                <input className="vh-input" inputMode="decimal" aria-label={t('mg.p.tierPct')} value={x.pct} onChange={(e) => setTier(i, { pct: decOnly(e.target.value) })} />
                <span>{range(x)}</span>
                <button type="button" className="pl-x" aria-label={t('co.remove')} title={t('co.remove')} onClick={() => setTiers(tiers.filter((_, j) => j !== i))}><X size={16} aria-hidden /></button>
              </div>
            ))}
            <button type="button" className="pl-add" onClick={() => setTiers([...tiers, { minQty: '', pct: '' }])}>
              <Plus size={14} weight="bold" aria-hidden />{t('mg.p.addTier')}
            </button>
          </Group>

          <Group heading="mg.p.limits" sub="mg.p.limitsSub">
            <div className="pl-fields">
              {field('minDepositPct', '%', 'mg.p.minDeposit', 'mg.p.minDepositHint')}
              {field('adjustThresholdPct', '%', 'mg.p.threshold', 'mg.p.thresholdHint')}
            </div>
          </Group>
        </div>

        <aside className="pl-col">
          <TryPrice version={cur.version} draft={[values, tiers]} current={[base, tiersOf(cur)]} />
          <section className="wk-block pl-history">
            <h2>{t('mg.p.history')}</h2>
            <ul>
              {versions.map((v) => (
                <li key={v.version}>
                  <span><b>v{v.version}</b>{v.note ? ` · ${v.note}` : ''}</span>
                  <small>{v.active ? t('mg.active') : new Date(v.createdAt).toLocaleDateString(locale)}</small>
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>

      {count > 0 && (
        <div className="pl-bar">
          <div className="pl-bar-msg" role="status">
            <b>{t('mg.p.unsaved', { n: count })}</b>
            {problem ? <small className="pl-bad">{t(problem)}</small> : <small>{t('mg.p.unsavedSub')}</small>}
          </div>
          <div className="pl-bar-note">
            <input className="vh-input" aria-label={t('mg.p.note')} placeholder={t('mg.p.note')} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
            <ReasonPicks keys={REASONS} onPick={setNote} disabled={busy} />
          </div>
          <button type="button" className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={discard}>{t('mg.p.discard')}</button>
          <button type="button" className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || !!problem} onClick={save}>{t('mg.p.save', { v: Math.max(...versions.map((v) => v.version)) + 1 })}</button>
        </div>
      )}
    </div>
  )
}

function Group({ heading, sub, children }: { heading: string; sub: string; children: ReactNode }) {
  const t = useT()
  return (
    <section className="wk-block">
      <div>
        <h2>{t(heading)}</h2>
        <p className="sd-sub">{t(sub)}</p>
      </div>
      {children}
    </section>
  )
}

function TryPrice({ version, draft, current }: { version: number; draft: [Values, TierDraft[]]; current: [Values, TierDraft[]] }) {
  const t = useT()
  const [s, setS] = useState<Sample>({ type: '3', complexity: 'Medium', chars: '200', qty: '20', materials: '5000' })
  const now = quote(...draft, s)
  const was = quote(...current, s)
  const delta = now.total - was.total
  const text = (k: 'chars' | 'qty' | 'materials', label: string) => (
    <label>{t(label)}<input inputMode="numeric" value={s[k]} onChange={(e) => setS({ ...s, [k]: intOnly(e.target.value) })} /></label>
  )
  const line = (label: string, value: string) => <div><dt>{t(label)}</dt><dd>{value}</dd></div>
  return (
    <section className="pl-try">
      <div>
        <h2>{t('mg.p.try')}</h2>
        <p>{t('mg.p.trySub')}</p>
      </div>
      <div className="pl-try-form">
        <label>{t('mg.p.tryType')}
          <select value={s.type} onChange={(e) => setS({ ...s, type: e.target.value as Sample['type'] })}>
            {TYPES.map((x) => <option key={x} value={x}>{t(`mg.p.type${x}`)}</option>)}
          </select>
        </label>
        <label>{t('mg.p.tryCx')}
          <select value={s.complexity} onChange={(e) => setS({ ...s, complexity: e.target.value as Sample['complexity'] })}>
            {LEVELS.map((x) => <option key={x} value={x}>{t(`mg.p.k${x}`)}</option>)}
          </select>
        </label>
        {text('chars', 'mg.p.tryChars')}
        {text('qty', 'mg.p.tryQty')}
        {text('materials', 'mg.p.tryMat')}
      </div>
      <dl>
        {line('mg.p.tryWrite', fmt(now.write))}
        {line('mg.p.tryDisc', `${now.discount}%`)}
        {line('mg.p.trySetup', fmt(now.setup))}
        {line('mg.p.tryDeposit', fmt(now.deposit))}
      </dl>
      <div className="pl-total">
        <span>{t('mg.p.tryTotal')}</span>
        <b>{fmt(now.total)}</b>
        <small>{delta === 0 ? t('mg.p.trySame') : t(delta > 0 ? 'mg.p.tryUp' : 'mg.p.tryDown', { d: fmt(Math.abs(delta)), v: version, old: fmt(was.total) })}</small>
      </div>
    </section>
  )
}
