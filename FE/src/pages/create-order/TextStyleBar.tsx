import { useEffect, useRef, useState, type RefObject } from 'react'
import { CaretDown, Check, Eraser, TextItalic, TextStrikethrough, TextUnderline } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { SIZE_MAX, SIZE_MIN, applyStyle, length, offsetAt, rangeStyle, type Span, type StyleChange } from './textSpans'

/** The heights offered in the letter height box, in millimetres (any other height from 4 to 100 can be typed). */
const SIZES = [4, 5, 6, 8, 10, 12, 14, 16, 20, 24, 30, 36, 48, 60, 72, 100]

/**
 * The toolbar under the message box, laid out like a word processor's: italic, underline, double underline and
 * strikethrough as buttons that stay pressed while the words they act on carry that style, a letter height box (type a
 * height and press Enter, or open its list), and a separate eraser that clears the formatting.
 *
 * Every tool works on the words selected in the box; with nothing selected it works on the whole text (owner 2026-12-08).
 * The box keeps showing plain letters, on purpose: the browser never draws a style, the preview picture (drawn by the
 * backend from the robot's strokes) is the only place a style shows. There is no list of the formatted parts under the
 * tools (owner 2026-12-08): select words and the pressed buttons and the height box say how they are formatted.
 */
export default function TextStyleBar({ box, text, spans, onChange }: {
  box: RefObject<HTMLTextAreaElement | null>
  text: string
  spans: Span[]
  onChange: (spans: Span[]) => void
}) {
  const t = useT()
  const [note, setNote] = useState('')
  const [, setTick] = useState(0)
  const total = length(text)

  // The textarea keeps its selection after it loses the focus, so the tools read it from the element itself; the
  // events only draw the toolbar again so its pressed buttons follow the selection.
  useEffect(() => {
    const el = box.current
    if (!el) return
    const redraw = () => setTick((n) => n + 1)
    const onDoc = () => { if (document.activeElement === el) redraw() }
    document.addEventListener('selectionchange', onDoc)
    for (const ev of ['select', 'keyup', 'mouseup', 'focus'] as const) el.addEventListener(ev, redraw)
    return () => {
      document.removeEventListener('selectionchange', onDoc)
      for (const ev of ['select', 'keyup', 'mouseup', 'focus'] as const) el.removeEventListener(ev, redraw)
    }
  }, [box])

  /** The characters the tools act on, as the backend counts them: the selection, or the whole text. */
  const range = (): [number, number] => {
    const el = box.current
    if (!el || el.selectionStart === el.selectionEnd) return [0, total]
    return [offsetAt(text, el.selectionStart), offsetAt(text, el.selectionEnd)]
  }
  const [from, to] = range()
  const whole = from === 0 && to === total
  const now = rangeStyle(spans, total, from, to)
  const shownSize = typeof now.size === 'number' ? String(now.size) : ''

  const change = (what: StyleChange) => {
    const [a, b] = range()
    const next = applyStyle(spans, total, a, b, what)
    if (!next) return setNote(t('co.fmt.tooMany'))
    setNote('')
    onChange(next)
  }

  // ---- the letter height box: what is typed is applied on Enter, when the box is left, or by a pick in its list
  const [draft, setDraft] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const sizeBox = useRef<HTMLDivElement>(null)
  const sizeInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open) return
    const away = (e: PointerEvent) => { if (!sizeBox.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('pointerdown', away)
    return () => document.removeEventListener('pointerdown', away)
  }, [open])

  const setSize = (mm: number | null) => {
    setDraft(null)
    setOpen(false)
    if (mm === null ? now.size === null : now.size === mm) return
    change({ size: mm })
  }

  const commitDraft = () => {
    if (draft === null) return
    const typed = draft.trim()
    if (typed === shownSize) return setDraft(null)
    if (!typed) return setSize(null)
    const mm = Number(typed)
    if (!Number.isFinite(mm) || mm < SIZE_MIN || mm > SIZE_MAX) {
      setDraft(null)
      return setNote(t('co.fmt.badSize'))
    }
    setSize(Math.round(mm * 10) / 10)
  }

  // The buttons must not take the focus away from the box, or its selection is lost on some browsers.
  const keep = (e: React.MouseEvent) => e.preventDefault()
  const toggle = (label: string, icon: React.ReactNode, what: StyleChange, on: boolean, key: string, extra = '') => (
    <button key={key} type="button" className={`co-fmt-tog${extra}${on ? ' on' : ''}`} aria-pressed={on}
      onMouseDown={keep} onClick={() => change(what)} aria-label={label} title={label}>
      {icon}
    </button>
  )
  const weight = (on: boolean) => (on ? 'bold' : 'regular')

  return (
    <div className="co-fmt">
      <span className="co-group-label">{t('co.fmt.title')}</span>
      <div className="co-fmt-row" role="toolbar" aria-label={t('co.fmt.title')}>
        <div className="co-fmt-group" role="group" aria-label={t('co.fmt.styles')}>
          {toggle(t('co.fmt.italic'), <TextItalic size={18} weight={weight(now.italic)} aria-hidden="true" />, { toggle: 'italic' }, now.italic, 'i')}
          {toggle(t('co.fmt.underline'), <TextUnderline size={18} weight={weight(now.underline === 'single')} aria-hidden="true" />, { underline: 'single' }, now.underline === 'single', 'u')}
          {toggle(t('co.fmt.double'), <TextUnderline size={18} weight={weight(now.underline === 'double')} aria-hidden="true" />, { underline: 'double' }, now.underline === 'double', 'd', ' co-fmt-tog--double')}
          {toggle(t('co.fmt.strike'), <TextStrikethrough size={18} weight={weight(now.strike)} aria-hidden="true" />, { toggle: 'strike' }, now.strike, 's')}
        </div>

        <div className={`co-fmt-size${now.size !== null ? ' on' : ''}`} ref={sizeBox}>
          <input ref={sizeInput} inputMode="decimal" aria-label={t('co.fmt.size')} title={t('co.fmt.size')}
            placeholder={now.size === 'mixed' ? '' : t('co.fmt.sizeDefault')}
            value={draft ?? shownSize}
            onFocus={(e) => e.currentTarget.select()}
            onChange={(e) => setDraft(e.target.value.replace(/[^\d.,]/g, '').replace(',', '.').slice(0, 5))}
            onBlur={commitDraft}
            onKeyDown={(e) => {
              if (e.key === 'Enter') { e.preventDefault(); commitDraft() }
              else if (e.key === 'Escape') { setDraft(null); setOpen(false) }
              else if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true) }
            }} />
          <span className="co-fmt-unit" aria-hidden="true">mm</span>
          <button type="button" className="co-fmt-size-open" aria-haspopup="listbox" aria-expanded={open}
            aria-label={t('co.fmt.sizeMenu')} title={t('co.fmt.sizeMenu')}
            onMouseDown={keep} onClick={() => setOpen((v) => !v)}>
            <CaretDown size={12} weight="bold" aria-hidden="true" />
          </button>
          {open && (
            <ul className="co-fmt-size-menu" role="listbox" aria-label={t('co.fmt.sizeMenu')}>
              <li role="option" aria-selected={now.size === null}>
                <button type="button" onMouseDown={keep} onClick={() => setSize(null)}>
                  <span>{t('co.fmt.sizeDefault')}</span>{now.size === null && <Check size={14} weight="bold" aria-hidden="true" />}
                </button>
              </li>
              {SIZES.map((mm) => (
                <li key={mm} role="option" aria-selected={now.size === mm}>
                  <button type="button" onMouseDown={keep} onClick={() => setSize(mm)}>
                    <span>{t('co.fmt.sizeMm', { n: mm })}</span>{now.size === mm && <Check size={14} weight="bold" aria-hidden="true" />}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <span className="co-fmt-sep" aria-hidden="true" />
        <button type="button" className="co-fmt-clear" onMouseDown={keep} onClick={() => change({ clear: true })}>
          <Eraser size={16} aria-hidden="true" /><span>{t('co.fmt.clear')}</span>
        </button>
      </div>
      <span className="co-fmt-scope" role="status">
        {whole ? t('co.fmt.scopeAll') : t('co.fmt.scopeSel', { n: to - from })}
      </span>
      <span className="co-sub-hint">{t('co.fmt.hint')}</span>
      {note && <span className="co-fmt-note" role="alert">{note}</span>}
    </div>
  )
}
