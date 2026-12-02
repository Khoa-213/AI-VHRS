import { api } from './api'

/** Public certificate check behind the QR code (U8): `GET /verify/{code}`, no sign-in. */
export type VerifyStatus = 'VALID' | 'NOT_PRODUCED' | 'REVOKED'

export interface Verification {
  code: string
  status: VerifyStatus
  statusText: string
  statement: string
  watermarkText: string
  orderType: string
  orderTypeLabel: string
  paperSize: string | null
  pages: number | null
  quantity: number
  issuedAt: string
  productionLockedAt: string | null
  writtenAt: string | null
}

/** Public, no sign-in. The code may have a dash or not and any letter case. */
export async function verifyCode(code: string): Promise<Verification> {
  const v = await api<{
    code: string; status: VerifyStatus; status_text: string; statement: string; watermark_text: string; order_type: string
    order_type_label: string; paper_size: string | null; pages: number | null; quantity: number; issued_at: string
    production_locked_at: string | null; written_at: string | null
  }>(`/verify/${encodeURIComponent(code.trim())}`, { auth: false })
  return {
    code: v.code, status: v.status, statusText: v.status_text, statement: v.statement, watermarkText: v.watermark_text,
    orderType: v.order_type, orderTypeLabel: v.order_type_label, paperSize: v.paper_size, pages: v.pages, quantity: v.quantity,
    issuedAt: v.issued_at, productionLockedAt: v.production_locked_at, writtenAt: v.written_at,
  }
}
