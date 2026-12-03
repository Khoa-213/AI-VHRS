import { STATUS_GROUP, STATUS_STEP, STEP_KEYS, orderLink, type StatusGroup } from '../../constants/orderStatus'
import { useLocale, useT } from '../../i18n'
import { Link } from '../../router/router'
import type { Order } from '../../services/orders'
import { fmt } from '../../utils/format'
import { draftPathFor } from '../create-order/draft'

const groupOf = (o: Order): StatusGroup | 'draft' => (o.status === 'DRAFT' ? 'draft' : STATUS_GROUP[o.status])

/**
 * An order in the customer's lists: the name and code, the five steps as a rail, the state as a
 * coloured pill (with "Take action" when the next move is the customer's), and the price when asked for.
 */
export default function OrderRow({ order: o, showTotal = false }: { order: Order; showTotal?: boolean }) {
  const t = useT()
  const locale = useLocale()
  const group = groupOf(o)
  const draft = group === 'draft'
  const step = STATUS_STEP[o.status]
  const date = new Date(draft ? o.savedAt : o.submittedAt ?? o.createdAt).toLocaleDateString(locale)
  const total = o.total !== null ? fmt(o.total) : o.estMax !== null ? (o.estMin === o.estMax ? fmt(o.estMax) : `${fmt(o.estMin ?? 0)} – ${fmt(o.estMax)}`) : ''

  return (
    <Link to={draft ? draftPathFor(o.id) : orderLink(o.id, o.status)} className={`ac-row ac-row--${group}`}>
      <span className="ac-row-main">
        <span className="ac-row-title">{t(`ot.${o.type}`)}{!draft && ` × ${o.quantity}`}</span>
        <span className="vh-mono ac-row-meta">{o.code} · {date}</span>
      </span>
      {!draft && (
        <span className="ac-rail" role="img" aria-label={t('acct.row.progress', { n: step + 1, total: STEP_KEYS.length })}>
          {STEP_KEYS.map((k, i) => (
            <i key={k} title={t(k)} className={i < step || group === 'done' ? 'past' : i === step ? 'now' : ''} />
          ))}
        </span>
      )}
      <span className="ac-row-state">
        <span className="ac-pill"><i aria-hidden="true" />{t(draft ? 'dr.continue' : `os.${o.status}`)}</span>
        {group === 'action' && <span className="ac-row-act">{t('acct.row.act')} →</span>}
      </span>
      {showTotal && <span className="vh-mono ac-row-total">{total}</span>}
    </Link>
  )
}
