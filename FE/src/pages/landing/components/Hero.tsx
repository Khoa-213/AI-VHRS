import { useEffect, useRef } from 'react'
import { ORDER_HREF } from '../../../constants'
import { PAPERS, PRODUCTS } from '../../../constants/catalog'
import { useT } from '../../../i18n'
import fr3Arm from '../../../assets/fr3-arm.png'

const SAMPLE = PRODUCTS.find((p) => p.id === 'print') ?? PRODUCTS[0]
const PAPER = PAPERS.find((p) => p.id === 'cotton') ?? PAPERS[0]
/** The flourish the arm writes, from its flange (bottom right of the drawing) up and to the left, over the title, never through it. */
const INK = 'M436 258 C398 250 372 214 340 196 C306 176 282 196 300 212 C320 230 330 170 290 140 C256 114 230 140 246 152 C266 166 280 104 226 86 C180 70 140 96 96 74 C70 61 40 40 6 30'

/**
 * Hero. A calligraphy sheet (what the customer sends) slides in from the left, the FR3 arm
 * (what writes it) from the right, and they meet behind the slogan. Scrolling pulls them together.
 */
export default function Hero() {
  const t = useT()
  const ref = useRef<HTMLElement>(null)

  useEffect(() => {
    const el = ref.current
    if (!el || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let raf = 0
    const update = () => {
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        const r = el.getBoundingClientRect()
        const p = Math.min(1, Math.max(0, -r.top / Math.max(1, r.height)))
        el.style.setProperty('--hp', p.toFixed(3))
      })
    }
    // The arm turns a little toward the pointer, as if it were watching it.
    const look = (e: PointerEvent) => {
      if (e.pointerType !== 'mouse') return
      const r = el.getBoundingClientRect()
      el.style.setProperty('--ax', (((e.clientX - r.left) / r.width) * 2 - 1).toFixed(3))
      el.style.setProperty('--ay', (((e.clientY - r.top) / r.height) * 2 - 1).toFixed(3))
    }
    el.addEventListener('pointermove', look)
    document.addEventListener('scroll', update, { passive: true, capture: true })
    window.addEventListener('resize', update)
    update()
    return () => {
      cancelAnimationFrame(raf)
      document.removeEventListener('scroll', update, { capture: true })
      window.removeEventListener('resize', update)
      el.removeEventListener('pointermove', look)
    }
  }, [])

  return (
    <section id="top" ref={ref} className="lp-hero">
      <div className="lp-halo" aria-hidden="true" />

      <div className="lp-hero-title">
        <h1 className="lp-h1">
          <span className="lp-h1-brand">AI-VHRS</span>
          <span className="lp-h1-line">
            <span className="lp-h1-dim">make your</span> own style
          </span>
        </h1>
      </div>

      <div className="lp-hero-art" aria-hidden="true">
        <div className="lp-hand lp-hand--l">
          <div className="lp-hand-in">
            <div className="lp-sheet" style={{ background: PAPER.color, aspectRatio: SAMPLE.aspect }}>
              <span style={{ fontFamily: SAMPLE.font, color: SAMPLE.ink }}>{SAMPLE.text}</span>
            </div>
          </div>
        </div>
        <div className="lp-hand lp-hand--r">
          <div className="lp-hand-in">
            {/* The FR3 faces the title and writes a line of light out of its flange, in the ring's colours (owner 2026-12-04). */}
            <div className="lp-arm">
              <img src={fr3Arm} alt="" draggable={false} />
              <svg className="lp-arm-ink" viewBox="0 0 440 280" width="440" height="280">
                <defs>
                  <linearGradient id="lp-arm-ink-g" x1="1" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor="#f291ae" />
                    <stop offset=".5" stopColor="#ad83f5" />
                    <stop offset="1" stopColor="#729dff" />
                  </linearGradient>
                </defs>
                <path className="lp-arm-ink-glow" d={INK} pathLength={1} />
                <path className="lp-arm-ink-line" d={INK} pathLength={1} />
              </svg>
              <span className="lp-arm-tip" />
            </div>
          </div>
        </div>
      </div>

      <div className="lp-hero-foot">
        <div className="lp-hero-note">
          <span className="lp-eyebrow">{t('lp.eyebrow')}</span>
          <p className="lp-hero-sub">{t('lp.sub')}</p>
        </div>
        <div className="lp-chips">
          <a href="#showcase" className="lp-chip">{t('lp.explore')}</a>
          <a href={ORDER_HREF} className="lp-chip lp-chip--solid">{t('nav.startWriting')}</a>
        </div>
      </div>
    </section>
  )
}
