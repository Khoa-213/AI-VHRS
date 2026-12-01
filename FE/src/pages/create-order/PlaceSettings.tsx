import { createContext, useContext, useEffect, useId, useRef, useState, type Dispatch, type KeyboardEvent, type ReactNode, type SetStateAction } from 'react'
import { CaretDown, Check } from '@phosphor-icons/react'
import { useLocale, useT } from '../../i18n'
import type { Alignment, SheetSize } from '../../services/orders'
import { DEFAULT_PLACE, MARGIN_SIDES, VERTICAL_ALIGNS, type Place, type VerticalAlign } from './textPlace'
import './place-settings.css'

const ALIGNMENTS: Alignment[] = ['LEFT', 'CENTER', 'RIGHT', 'JUSTIFY']
const SHEET_MM: Record<SheetSize, [number, number]> = { A4: [210, 297], A5: [148, 210], A6: [105, 148] }

/** The open panel and how to close it, for what is inside it. */
const DropState = createContext<{ open: boolean; close: () => void }>({ open: false, close: () => {} })

/**
 * Where the words sit on the sheet (alignment, position, margins, line spacing) as three dropdowns. Each one is shown as a
 * small sheet, the way the paper shelf shows papers, so the customer sees the setting before reading it. Used in step 1 and
 * in the "Adjust margins" dialog of the later steps (`QuickTextStyle.tsx`); both edit the same form state.
 */
export default function PlaceSettings({ alignment, onAlignment, place, onPlace, sheet = 'A5' }: {
  /** null = nothing picked: the backend centres the text. */
  alignment: Alignment | null
  onAlignment: (a: Alignment | null) => void
  place: Place
  onPlace: Dispatch<SetStateAction<Place>>
  /** The sheet the margins are drawn on. */
  sheet?: SheetSize
}) {
  const t = useT()
  const locale = useLocale()
  const num = (v: string) => (v.trim() && Number.isFinite(Number(v)) ? Number(v).toLocaleString(locale) : v || '–')
  const margins = MARGIN_SIDES.map((k) => place[k])
  const marginText = margins.every((m) => m === margins[0]) ? num(margins[0]) : margins.map(num).join(' · ')
  const marginsChanged = MARGIN_SIDES.some((k) => place[k] !== DEFAULT_PLACE[k]) || place.spacing !== DEFAULT_PLACE.spacing

  return (
    <div className="co-psets">
      <SheetSelect
        label={t('co.align')}
        value={alignment ?? 'AUTO'}
        changed={alignment !== null}
        options={[
          { key: 'AUTO', name: t('co.align.auto'), hint: t('co.align.autoNote'), glyph: <AlignGlyph align="AUTO" /> },
          ...ALIGNMENTS.map((a) => ({ key: a, name: t(`co.align.${a}`), glyph: <AlignGlyph align={a} /> })),
        ]}
        onPick={(k) => onAlignment(k === 'AUTO' ? null : (k as Alignment))}
      />
      <SheetSelect
        label={t('co.place.vertical')}
        value={place.vertical}
        changed={place.vertical !== DEFAULT_PLACE.vertical}
        options={VERTICAL_ALIGNS.map((v) => ({ key: v, name: t(`co.place.${v}`), glyph: <PositionGlyph at={v} /> }))}
        onPick={(k) => onPlace((p) => ({ ...p, vertical: k as VerticalAlign }))}
      />
      <Drop
        label={t('co.place.margins')}
        value={t('co.place.sum', { m: marginText, s: num(place.spacing) })}
        glyph={<MarginGlyph place={place} sheet={sheet} />}
        changed={marginsChanged}
        popup="dialog"
        wide
      >
        <div className="co-psel-margins">
          <MarginGlyph place={place} sheet={sheet} big />
          <div className="co-psel-margins-form">
            <div className="co-place-grid">
              {MARGIN_SIDES.map((side) => (
                <label key={side} className="co-cell">
                  {t(`co.place.m.${side}`)}
                  <input
                    inputMode="decimal"
                    value={place[side]}
                    onChange={(e) => onPlace((p) => ({ ...p, [side]: e.target.value.replace(/[^\d.]/g, '').slice(0, 5) }))}
                  />
                </label>
              ))}
              <label className="co-cell">
                {t('co.place.spacing')}
                <input
                  inputMode="decimal"
                  value={place.spacing}
                  onChange={(e) => onPlace((p) => ({ ...p, spacing: e.target.value.replace(/[^\d.]/g, '').slice(0, 4) }))}
                />
              </label>
            </div>
            <span className="co-sub-hint">{t('co.place.note')}</span>
            {marginsChanged && (
              <button
                type="button"
                className="vh-link co-psel-reset"
                onClick={() => onPlace((p) => ({ ...DEFAULT_PLACE, vertical: p.vertical }))}
              >
                {t('co.place.reset')}
              </button>
            )}
          </div>
        </div>
      </Drop>
    </div>
  )
}

interface Option { key: string; name: string; hint?: string; glyph: ReactNode }

/** A dropdown of options, each drawn as a small sheet. Arrow keys move, Enter or Space picks, Escape closes. */
function SheetSelect({ label, value, options, changed, onPick }: {
  label: string
  value: string
  options: Option[]
  changed: boolean
  onPick: (key: string) => void
}) {
  const current = options.find((o) => o.key === value) ?? options[0]
  return (
    <Drop label={label} value={current.name} glyph={current.glyph} changed={changed} popup="listbox">
      <OptionList label={label} options={options} value={current.key} onPick={onPick} />
    </Drop>
  )
}

function OptionList({ label, options, value, onPick }: { label: string; options: Option[]; value: string; onPick: (key: string) => void }) {
  const { open, close } = useContext(DropState)
  const list = useRef<HTMLDivElement>(null)
  const items = () => Array.from(list.current?.querySelectorAll('[role=option]') ?? []) as HTMLButtonElement[]

  useEffect(() => {
    // Opening puts the focus on the chosen option, as a native select does.
    if (open) items().find((b) => b.getAttribute('aria-selected') === 'true')?.focus()
  }, [open])

  const keys = (e: KeyboardEvent<HTMLDivElement>) => {
    const all = items()
    const at = all.indexOf(document.activeElement as HTMLButtonElement)
    const go = (i: number) => all[(i + all.length) % all.length]?.focus()
    if (e.key === 'ArrowDown') go(at + 1)
    else if (e.key === 'ArrowUp') go(at - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(all.length - 1)
    else return
    e.preventDefault()
  }

  return (
    <div ref={list} role="listbox" aria-label={label} className="co-psel-list" onKeyDown={keys}>
      {options.map((o) => {
        const on = o.key === value
        return (
          <button
            key={o.key}
            type="button"
            role="option"
            aria-selected={on}
            tabIndex={on ? 0 : -1}
            className={`co-psel-opt${on ? ' on' : ''}`}
            onClick={() => {
              onPick(o.key)
              close()
            }}
          >
            <span className="co-psel-sheet">{o.glyph}</span>
            <span className="co-psel-opt-text">
              <span className="co-psel-opt-name">{o.name}</span>
              {o.hint && <span className="co-psel-opt-hint">{o.hint}</span>}
            </span>
            {on && <Check className="co-psel-tick" size={14} weight="bold" aria-hidden="true" />}
          </button>
        )
      })}
    </div>
  )
}

/**
 * The trigger (a small sheet, the setting's name and its value) and the panel under it. The panel stays in the page while
 * closed (`hidden`), so the fields keep their values for forms and tests; it opens upwards when there is no room below.
 */
function Drop({ label, value, glyph, changed, popup, wide = false, children }: {
  label: string
  value: string
  glyph: ReactNode
  changed: boolean
  popup: 'listbox' | 'dialog'
  wide?: boolean
  children: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [up, setUp] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const id = useId()

  const close = (refocus = true) => {
    setOpen(false)
    if (refocus) trigger.current?.focus()
  }

  useEffect(() => {
    if (!open) return
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  const toggle = () => {
    if (!open && trigger.current) {
      const r = trigger.current.getBoundingClientRect()
      const below = window.innerHeight - r.bottom
      setUp(below < (popup === 'dialog' ? 360 : 300) && r.top > below)
    }
    setOpen((o) => !o)
  }

  return (
    <div
      ref={root}
      className={`co-psel${open ? ' open' : ''}`}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && open) {
          // Inside the "Adjust margins" dialog, Escape closes this panel only.
          e.stopPropagation()
          e.preventDefault()
          close()
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="co-psel-btn"
        aria-haspopup={popup}
        aria-expanded={open}
        aria-controls={id}
        onClick={toggle}
        onKeyDown={(e) => {
          if (popup === 'listbox' && !open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
            e.preventDefault()
            toggle()
          }
        }}
      >
        <span className="co-psel-sheet">{glyph}</span>
        <span className="co-psel-text">
          <span className="co-psel-label">
            {label}
            {changed && <i className="co-psel-dot" aria-hidden="true" />}
          </span>
          <span className="co-psel-value">{value}</span>
        </span>
        <CaretDown className="co-psel-caret" size={14} weight="bold" aria-hidden="true" />
      </button>
      <div id={id} className={`co-psel-pop${up ? ' up' : ''}${wide ? ' wide' : ''}`} hidden={!open} role={popup === 'dialog' ? 'group' : undefined} aria-label={popup === 'dialog' ? label : undefined}>
        <DropState.Provider value={{ open, close }}>{children}</DropState.Provider>
      </div>
    </div>
  )
}

/* ---------- small sheets: paper white in both themes, with a folded corner, as on the paper shelf ---------- */

const W = 30
const H = 42
const FOLD = 7

function Paper({ children, big = false }: { children: ReactNode; big?: boolean }) {
  return (
    <svg className={`co-psheet${big ? ' big' : ''}`} viewBox={`0 0 ${W} ${H}`} aria-hidden="true" focusable="false">
      <path className="co-psheet-paper" d={`M0 0H${W - FOLD}L${W} ${FOLD}V${H}H0Z`} />
      <path className="co-psheet-fold" d={`M${W - FOLD} 0V${FOLD}H${W}Z`} />
      {children}
    </svg>
  )
}

/** Four lines of writing, set as the alignment sets them. "Auto" is centred (the backend's default), drawn fainter. */
function AlignGlyph({ align }: { align: Alignment | 'AUTO' }) {
  const left = 6
  const full = W - 12
  const lens = align === 'JUSTIFY' ? [1, 1, 1, 0.55] : [0.9, 0.6, 0.8, 0.45]
  return (
    <Paper>
      {lens.map((f, i) => {
        const len = full * f
        const x = align === 'LEFT' || align === 'JUSTIFY' ? left : align === 'RIGHT' ? left + full - len : left + (full - len) / 2
        return <line key={i} className={`co-psheet-ink${align === 'AUTO' ? ' soft' : ''}`} x1={x} x2={x + len} y1={14 + i * 5} y2={14 + i * 5} />
      })}
    </Paper>
  )
}

/** A block of three lines at the top, the middle or the bottom of the sheet. */
function PositionGlyph({ at }: { at: VerticalAlign }) {
  const top = at === 'TOP' ? 8 : at === 'MIDDLE' ? (H - 10) / 2 : H - 18
  return (
    <Paper>
      {[0.85, 0.65, 0.75].map((f, i) => {
        const len = (W - 12) * f
        return <line key={i} className="co-psheet-ink" x1={(W - len) / 2} x2={(W + len) / 2} y1={top + i * 5} y2={top + i * 5} />
      })}
    </Paper>
  )
}

/** The writing area inside the margins, to scale on the sheet, with lines as far apart as the line spacing. */
function MarginGlyph({ place, sheet, big = false }: { place: Place; sheet: SheetSize; big?: boolean }) {
  const [sw, sh] = SHEET_MM[sheet]
  const mm = (v: string, lo: number, hi: number, d: number) => {
    const n = Number(v)
    return Number.isFinite(n) && v.trim() ? Math.min(hi, Math.max(lo, n)) : d
  }
  const kx = W / sw
  const ky = H / sh
  const l = mm(place.left, 5, 80, 15) * kx
  const r = mm(place.right, 5, 80, 15) * kx
  const tp = mm(place.top, 5, 80, 15) * ky
  const b = mm(place.bottom, 5, 80, 15) * ky
  const w = Math.max(1, W - l - r)
  const h = Math.max(1, H - tp - b)
  const gap = 3.2 * mm(place.spacing, 0.8, 2.5, 1)
  const lines: number[] = []
  for (let y = tp + gap * 0.8; y < tp + h - 0.6 && lines.length < 12; y += gap) lines.push(y)
  return (
    <Paper big={big}>
      <rect className="co-psheet-frame" x={l} y={tp} width={w} height={h} />
      {lines.map((y, i) => (
        <line key={i} className="co-psheet-ink" x1={l + 1.4} x2={l + 1.4 + Math.max(0, w - 2.8) * (i % 3 === 2 ? 0.6 : 1)} y1={y} y2={y} />
      ))}
    </Paper>
  )
}
