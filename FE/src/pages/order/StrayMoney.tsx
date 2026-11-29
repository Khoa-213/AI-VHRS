import { useAsync } from '../../hooks/useAsync'
import { useT } from '../../i18n'
import { listPayments, type Order } from '../../services/orders'
import { orderRefunds } from '../../services/refunds'
import { RefundRow } from './PaidOrderPanel'

/**
 * Money that reached the workshop on a transaction that no longer counted (a closed link, an order that had stopped
 * waiting, a second payment). The backend flags it and tells the customer by a notification that opens this page, so the
 * page has to say it too: until the workshop opens the refund (`refundState: 'DUE'`) nothing else on the order shows it.
 *
 * `withRefunds`: also list the order's refund rows here. The paid-order panel lists them for the statuses it is shown in;
 * an order that still waits for its deposit, or a completed one, has no such panel, and the customer could neither follow
 * the refund nor give the account it should go to.
 */
export default function StrayMoney({ order, withRefunds }: { order: Order; withRefunds: boolean }) {
  const t = useT()
  const pays = useAsync(() => listPayments(order.id), [order.id, order.status], 30000)
  const refunds = useAsync(() => (withRefunds ? orderRefunds(order.id) : Promise.resolve([])), [order.id, order.status, withRefunds], 30000)
  const due = (pays.data ?? []).some((p) => p.refundState === 'DUE')
  const rows = withRefunds ? refunds.data ?? [] : []
  if (!due && !rows.length) return null
  return (
    <div className="vh-stack" style={{ gap: 12 }}>
      {due && (
        <div className="vh-callout vh-callout--amber" role="status">
          <b>{t('ov.strayTitle')}</b>
          <span>{t('ov.strayBody')}</span>
        </div>
      )}
      {rows.map((r) => <RefundRow key={r.id} order={order} refund={r} onChanged={async () => { await refunds.reload() }} />)}
    </div>
  )
}
