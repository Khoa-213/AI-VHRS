import { api } from './api'

/**
 * The journey of one of the customer's orders (`GET /orders/{id}/tracking`, `BE/docs/FE_API_GUIDE.md` 7z-24, 2026-12-08):
 * the order's moves and the carrier's reports on its waybills, newest first. It names nobody of the workshop and carries
 * no internal note; `reason` is only the carrier's reason for a failed or returned delivery.
 */
export interface TrackingEvent {
  at: string
  kind: 'ORDER' | 'SHIPMENT'
  /** An order status (`os.*`) for ORDER, a waybill status (`sp.status.*`) for SHIPMENT. */
  status: string
  waybillCode: string | null
  carrier: string | null
  reason: string | null
}

export interface Tracking {
  orderId: number
  orderStatus: string
  events: TrackingEvent[]
}

interface RawTracking {
  order_id: number
  order_status: string
  events: { at: string; kind: 'ORDER' | 'SHIPMENT'; status: string; waybill_code: string | null; carrier: string | null; reason: string | null }[]
}

export async function getTracking(id: number): Promise<Tracking> {
  const r = await api<RawTracking>(`/orders/${id}/tracking`)
  return {
    orderId: r.order_id,
    orderStatus: r.order_status,
    events: r.events.map((e) => ({ at: e.at, kind: e.kind, status: e.status, waybillCode: e.waybill_code, carrier: e.carrier, reason: e.reason })),
  }
}
