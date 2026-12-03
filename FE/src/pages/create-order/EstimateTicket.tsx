import { useEffect, useRef, useState } from 'react'
import { Copy, Drop, PenNib, Scroll, TextAa } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import { fmt } from '../../utils/format'
import './estimate-ticket.css'

const COUNT_MS = 650

const reducedMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

/** A number that runs from its last value to the new one, so a change of price is seen happening. */
function useRolling(value: number | null) {
  const [shown, setShown] = useState(value)
  const from = useRef(value)
  useEffect(() => {
    const start = from.current
    from.current = value
    if (value === null || start === null || start === value || reducedMotion()) {
      setShown(value)
      return
    }
    let frame = 0
    const began = performance.now()
    const tick = (now: number) => {
      const k = Math.min(1, (now - began) / COUNT_MS)
      const eased = 1 - Math.pow(1 - k, 3)
      setShown(Math.round(start + (value - start) * eased))
      if (k < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [value])
  return shown
}

interface Material { name: string; swatch?: string | null }

/**
 * The instant estimate as a ticket torn from the workshop's pad: the materials as small labelled tags (the paper's tone
 * and the ink's colour as swatches), the quantity and the counted characters as two tiles, a perforation, then the price,
 * which runs to its new value and catches a glint of light when it changes.
 */
export default function EstimateTicket({ paper, pen, ink, fallback, qty, chars, priceMin, priceMax, notes }: {
  paper: Material | null
  pen: Material | null
  ink: Material | null
  /** Said instead of the tags when nothing is chosen yet (or the workshop chooses). */
  fallback: string
  qty: number
  /** Characters the price counts; null before the first estimate. */
  chars: string | null
  priceMin: number | null
  priceMax: number | null
  notes: string[]
}) {
  const t = useT()
  const lo = useRolling(priceMin)
  const hi = useRolling(priceMax)
  const [flash, setFlash] = useState(0)
  const seen = useRef(`${priceMin}-${priceMax}`)
  useEffect(() => {
    const key = `${priceMin}-${priceMax}`
    if (key !== seen.current && priceMax !== null) setFlash((n) => n + 1)
    seen.current = key
  }, [priceMin, priceMax])

  const say = (a: number | null, b: number | null) => (a === null || b === null ? '–' : a === b ? fmt(b) : `${fmt(a)} – ${fmt(b)}`)
  const price = say(lo, hi)
  // Read once, at the value it lands on: the running number would be read at every step.
  const final = say(priceMin, priceMax)
  const tags = [
    { key: 'paper', label: t('co.paper'), m: paper, icon: <Scroll size={14} aria-hidden="true" /> },
    { key: 'pen', label: t('co.pen'), m: pen, icon: <PenNib size={14} aria-hidden="true" /> },
    { key: 'ink', label: t('co.ink'), m: ink, icon: <Drop size={14} weight="fill" aria-hidden="true" /> },
  ].filter((x) => x.m)

  return (
    <section className="co-ticket" aria-labelledby="co-ticket-title">
      <header className="co-ticket-head">
        <span id="co-ticket-title" className="co-ticket-title">{t('co.estimate')}</span>
        <span className="co-ticket-live"><i aria-hidden="true" />{t('co.est.live')}</span>
      </header>

      <div className="co-ticket-block">
        <span className="co-ticket-label">{t('co.sum.materials')}</span>
        {tags.length ? (
          <ul className="co-ticket-tags">
            {tags.map((x, i) => (
              <li key={x.key} className={`co-ticket-tag co-ticket-tag--${x.key}`} style={{ ['--i' as string]: i }} title={x.label}>
                {x.m?.swatch ? <span className="co-ticket-swatch" style={{ background: x.m.swatch }} aria-hidden="true" /> : x.icon}
                <span className="co-ticket-tag-kind">{x.label}</span>
                <span className="co-ticket-tag-name">{x.m?.name}</span>
              </li>
            ))}
          </ul>
        ) : (
          <span className="co-ticket-empty">{fallback}</span>
        )}
      </div>

      <div className="co-ticket-tiles">
        <div className="co-ticket-tile">
          <Copy size={18} aria-hidden="true" />
          <span className="co-ticket-label">{t('co.sum.qty')}</span>
          <b key={qty} className="co-ticket-num vh-mono">{qty}</b>
        </div>
        <div className="co-ticket-tile">
          <TextAa size={18} aria-hidden="true" />
          <span className="co-ticket-label">{t('co.chars.label')}</span>
          <b key={chars ?? ''} className="co-ticket-num vh-mono">{chars ?? '–'}</b>
        </div>
      </div>

      <div className="co-ticket-tear" aria-hidden="true" />

      <div className="co-ticket-price">
        <span className="co-ticket-label">{t('co.range')}</span>
        <b key={flash} className={`co-ticket-total${flash ? ' glint' : ''}`} aria-hidden="true">{price}</b>
        <output className="co-ticket-sr" aria-live="polite">{final}</output>
      </div>

      {notes.length > 0 && (
        <ul className="co-ticket-notes">
          {notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
    </section>
  )
}
