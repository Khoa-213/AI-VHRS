import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocale, useT } from '../../i18n'
import type { PrivacyPolicy } from '../../services/orders'
import BrandLogo from '../../components/ui/BrandLogo'
import './privacy-dialog.css'

/** `**bold**` inside one line. */
const inline = (s: string): ReactNode[] =>
  s.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <b key={i}>{part}</b> : <Fragment key={i}>{part}</Fragment>))

/**
 * The policy body is light markdown: `#`/`###` headings, `- ` bullets, paragraphs. Laid out like the quotation PDF
 * (`BE/app/services/quotation_pdf.py`): section titles, bullets with a small accent square, and a paragraph that opens
 * with a bold label (`**Cam kết:** ...`) as the accent callout.
 */
function PolicyBody({ body }: { body: string }) {
  const out: ReactNode[] = []
  let items: string[] = []
  let terms: { n: string; label?: string; text: string }[] = []
  const flush = () => {
    if (items.length) out.push(<ul key={`u${out.length}`} className="pv-list">{items.map((x, i) => <li key={i}>{inline(x)}</li>)}</ul>)
    // Numbered clauses ("1. Label: text") read like the rows of the quotation table: number, label, text.
    if (terms.length) out.push(
      <ol key={`o${out.length}`} className="pv-terms">
        {terms.map((x) => (
          <li key={x.n}>
            <span className="pv-n">{x.n.padStart(2, '0')}</span>
            <span>{x.label && <b>{x.label}: </b>}{inline(x.text)}</span>
          </li>
        ))}
      </ol>)
    items = []
    terms = []
  }
  for (const raw of body.split('\n')) {
    const line = raw.trim()
    if (line.startsWith('- ')) { items.push(line.slice(2)); continue }
    const num = /^(\d+)\.\s+(.*)$/.exec(line)
    if (num) {
      const lab = /^([^:*]{1,40}):\s+(.+)$/.exec(num[2])
      terms.push(lab ? { n: num[1], label: lab[1], text: lab[2] } : { n: num[1], text: num[2] })
      continue
    }
    flush()
    if (!line || line === '---') continue
    const h = /^(#{1,4})\s+(.*)$/.exec(line)
    if (h) out.push(<h3 key={out.length} className="pv-sec">{inline(h[2])}</h3>)
    else if (/^\*\*[^*]+:\*\*/.test(line)) out.push(<p key={out.length} className="pv-note">{inline(line)}</p>)
    else out.push(<p key={out.length}>{inline(line)}</p>)
  }
  flush()
  return <>{out}</>
}

interface Props {
  policy: PrivacyPolicy
  busy: boolean
  onAgree: () => void
  onDecline: () => void
  onClose: () => void
  /** Button texts; the defaults are for the order page after the sketch. */
  agreeLabel?: string
  declineLabel?: string
}

/** The agree button stays disabled until the customer has scrolled the whole policy. */
export default function PrivacyDialog({ policy, busy, onAgree, onDecline, onClose, agreeLabel, declineLabel }: Props) {
  const t = useT()
  const locale = useLocale()
  const dialog = useRef<HTMLDialogElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const [progress, setProgress] = useState(0)
  const [read, setRead] = useState(false)

  useEffect(() => {
    const el = dialog.current!
    const previousOverflow = document.body.style.overflow
    el.showModal()
    document.body.style.overflow = 'hidden'
    return () => {
      el.close()
      document.body.style.overflow = previousOverflow
    }
  }, [])

  const measure = () => {
    const el = scroller.current
    if (!el) return
    const max = el.scrollHeight - el.clientHeight
    const atEnd = max <= 4 || el.scrollTop >= max - 4
    setProgress(max <= 0 ? 1 : Math.min(1, el.scrollTop / max))
    // Once read, stays read: scrolling back up to re-read does not lock the button again.
    if (atEnd) setRead(true)
  }

  useEffect(() => {
    measure()
    const el = scroller.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [policy.body])

  const title = policy.title ?? t('ov.privacyTitle')
  const today = new Date().toLocaleDateString(locale, { day: '2-digit', month: '2-digit', year: 'numeric' })
  const workshop = t('ov.pvWorkshop')

  return (
    <dialog ref={dialog} className="pv" aria-labelledby="pv-title" onCancel={onClose}
      onClick={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="pv-card">
        <div className="pv-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)} aria-label={t('ov.privacyProgress')}>
          <span style={{ width: `${progress * 100}%` }} />
        </div>
        <button className="pv-x" onClick={onClose} aria-label={t('ov.privacyClose')}>×</button>
        <div className="pv-desk" ref={scroller} onScroll={measure} tabIndex={0}>
          <article className="pv-sheet">
            <header className="pv-head">
              <span className="pv-logo"><BrandLogo theme="light" /></span>
              <div className="pv-org">
                <b>{workshop}</b>
                <span>{t('ov.pvTagline')}</span>
                <span>{t('ov.pvDocKind')}</span>
              </div>
            </header>
            <div className="pv-rule" aria-hidden />
            <p className="pv-eyebrow">{t('ov.pvEyebrow', { v: policy.version })}</p>
            <h2 id="pv-title" className="pv-title">{title}</h2>
            <p className="pv-dear">{t('ov.pvDear')}</p>
            <dl className="pv-meta">
              <div><dt>{t('ov.pvVersion')}</dt><dd>{policy.version}</dd></div>
              <div><dt>{t('ov.pvViewed')}</dt><dd>{today}</dd></div>
            </dl>
            <div className="pv-body">
              <PolicyBody body={policy.body} />
            </div>
            <footer className="pv-sheet-foot">
              <b>AI-VHRS</b> · {workshop} · {title} · v{policy.version}
            </footer>
          </article>
        </div>
        <footer className="pv-foot">
          <p className="pv-hint" role="status">{read ? t('ov.privacyReadDone') : t('ov.privacyScroll')}</p>
          <div className="pv-actions">
            <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={onDecline}>{declineLabel ?? t('ov.decline')}</button>
            <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || !read} onClick={onAgree}>{agreeLabel ?? t('ov.agreeView')}</button>
          </div>
        </footer>
      </div>
    </dialog>
  )
}
