import type { CSSProperties, ReactNode } from 'react'
import { ORDER_HREF } from '../../constants'
import { useT } from '../../i18n'
import { Link } from '../../router/router'
import Page from '../layout/Page'

/** Dot timeline: dots before `idx` are done, the dot at `idx` is current. */
export function OrderTimeline({ labels, idx }: { labels: string[]; idx: number }) {
  return (
    <div className="vh-timeline">
      {labels.map((label, i) => (
        <div key={label} className={i < idx ? 'done' : i === idx ? 'now' : ''} style={{ '--i': i } as CSSProperties}>
          <i />
          <span>{label}</span>
        </div>
      ))}
    </div>
  )
}

/**
 * `swatch`: the real colour of what the row names (the paper, the ink), shown as a dot before the value.
 * `peek`: a picture that pops up beside the row while the pointer is on it (the pen's line, the ink's drop), decorative.
 */
export function SpecRows({ rows }: { rows: { k: string; v: string; swatch?: string; peek?: ReactNode }[] }) {
  return (
    <div className="vh-rows">
      {rows.map((r) => (
        <div key={r.k} className={`vh-row${r.peek ? ' vh-row--peek' : ''}`}>
          <span>{r.k}</span>
          <span>{r.swatch && <i className="vh-swatch" style={{ background: r.swatch }} aria-hidden="true" />}{r.v}</span>
          {r.peek && <span className="vh-peek" aria-hidden="true">{r.peek}</span>}
        </div>
      ))}
    </div>
  )
}

/** Shown when the order list is empty (for example after clearing storage by hand). */
export function NoOrder({ label }: { label: string }) {
  const t = useT()
  return (
    <Page label={label} width={720}>
      <div className="vh-panel" style={{ alignItems: 'flex-start' }}>
        <span className="vh-eyebrow">{t('np.eyebrow')}</span>
        <h1 className="vh-h1">{t('np.title')}</h1>
        <p className="vh-lede">{t('np.lede')}</p>
        <Link to={ORDER_HREF} className="vh-btn vh-btn--primary">{t('np.cta')}</Link>
      </div>
    </Page>
  )
}
