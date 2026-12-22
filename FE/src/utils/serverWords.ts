import type { Lang, TFn } from '../i18n'

/**
 * Sentences the backend writes in Vietnamese and sends for the screen. In Vietnamese they are shown as sent; in English
 * and Japanese the known shapes are worded from the dictionaries, and anything else falls back to a general sentence,
 * so a page never mixes in a language that was not chosen.
 */

/** Configuration names quoted in a sentence (`GHN_TOKEN`, `ESMS_API_KEY` ...): technical identifiers, kept as they are. */
const envNames = (s: string): string[] => [...new Set(s.match(/\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g) ?? [])]

/** Why a run-time switch value cannot be chosen on this server (`why`, or the message of `409 SWITCH_NOT_AVAILABLE`). */
export function switchWhy(t: TFn, lang: Lang, why: string): string {
  if (lang === 'vi' || !why) return why
  if (why.startsWith('Không nhà cung cấp nào')) return t('rs.why.noProvider')
  const names = envNames(why)
  return names.length ? t('adm.switch.unavailableVars', { vars: names.join(', ') }) : t('adm.switch.unavailable')
}

/** The line under a run-time switch about the keys the server has (`note`). */
export function switchNote(t: TFn, lang: Lang, note: string): string {
  if (lang === 'vi' || !note) return note
  if (note.startsWith('Máy chủ chưa có khoá')) return t('rs.note.noKey')
  const have = /^Có khoá trên máy chủ: (.*?)\.(?: |$)/.exec(note)
  if (!have) return ''
  const lack = /Chưa có khoá: (.*?) \(/.exec(note)
  const first = have[1].startsWith('chưa có') ? t('rs.note.haveNone') : t('rs.note.have', { names: have[1] })
  return lack ? `${first} ${t('rs.note.lack', { names: lack[1] })}` : first
}

/** Brand names of the AI providers, as the backend names them in the consent sentence (`htr_hints.PROVIDER_LABEL`). */
const PROVIDER_LABEL: Record<string, string> = { gemini: 'Google (Gemini)', anthropic: 'Anthropic (Claude)' }

/**
 * The sentence under the "let the AI check the photo" box, which the customer agrees to. The backend writes it in
 * Vietnamese (`photo_ai.consent_text`); in English and Japanese the same four points are said from its providers.
 */
export function photoConsentText(t: TFn, lang: Lang, info: { consentText: string; providers: string[] }): string {
  if (lang === 'vi') return info.consentText
  const names = info.providers.map((p) => PROVIDER_LABEL[p] ?? p)
  const who = names.length === 0 ? t('co.ai.ct.anyAi') : names.length === 1 ? names[0]
    : t('co.ai.ct.or', { list: names.slice(0, -1).join(', '), last: names[names.length - 1] })
  const parts = [t('co.ai.ct.to', { who })]
  if (info.providers.includes('gemini')) parts.push(t('co.ai.ct.gemini'))
  if (info.providers.includes('anthropic')) parts.push(t('co.ai.ct.anthropic'))
  parts.push(t('co.ai.ct.result'))
  return parts.join(lang === 'ja' ? '' : ' ')
}

/** Reasons the backend writes on an order's status changes (`status_histories.reason`), word for word. */
const REASON_EXACT: Record<string, string> = {
  'Tiếp nhận đơn': 'sr.accepted',
  'Yêu cầu bổ sung thông tin': 'sr.needInfo',
  'Bắt đầu viết': 'sr.writingStarted',
  'Robot viết xong': 'sr.written',
  'Technical Staff bắt đầu chuẩn bị': 'sr.preparing',
  'Hãng vận chuyển đã nhận hàng': 'sr.carrierPicked',
  'Giao hàng thành công': 'sr.delivered',
  'Đặt cọc thành công': 'sr.depositPaid',
  'Thanh toán cuối thành công': 'sr.finalPaid',
  'Không còn khoản phải thanh toán': 'sr.nothingDue',
  'Khách chấp nhận chính sách riêng tư': 'sr.privacyAccepted',
  'Khách từ chối chính sách riêng tư': 'sr.privacyRefused',
  'Khách yêu cầu chỉnh phác thảo/báo giá': 'sr.changesAsked',
  'Khách đã nhận hàng tại xưởng': 'sr.pickedUp',
  'Xếp lịch sản xuất': 'sr.scheduled',
  'Xếp lại lịch sản xuất': 'sr.rescheduled',
  'Báo giá hết hạn (BR-08)': 'sr.quoteExpired',
  'Tự nghiệm thu do quá hạn': 'sr.autoAccepted',
  'Khách nghiệm thu sản phẩm': 'sr.customerAccepted',
  'Đã tải ảnh sản phẩm, QC đạt': 'sr.qcPassed',
  'Ước tính lại thời gian giao khi đặt cọc': 'sr.etaRecalc',
  'Lấy giấy cho job': 'sr.stock.take',
  'Tồn đầu khi tạo vật tư': 'sr.stock.opening',
  'Thay bút trên robot': 'sr.stock.penSwap',
  'Trừ khi viết xong (job chuẩn bị trước khi có xuất kho)': 'sr.stock.afterWriting',
  'BR-23: xoá ảnh của khách sau 90 ngày': 'sr.audit.purgePhotos',
  'NFR-12: xoá ảnh phiếu mẫu sau 90 ngày': 'sr.audit.purgeSheets',
  'chi phí AI ước tính chạm ngưỡng ngân sách': 'sr.audit.budget',
  'sai mật khẩu xác nhận': 'sr.audit.badPassword',
  'Khách xoá cuộc chat': 'sr.audit.chatDeleted',
  'Khách xoá đơn nháp; cảnh báo an toàn của trợ lý AI được giữ': 'sr.audit.draftDeleted',
  'Tự huỷ: Quá hạn nhận hàng tại xưởng: khách không đến nhận sau khi xưởng đã liên hệ và báo hạn chót.': 'sr.pickupExpired',
}

const ETA_KIND: Record<string, string> = {
  'Lịch sản xuất': 'sr.eta.plan', 'Đổi lịch sản xuất': 'sr.eta.change', 'Sự cố, xếp lại lịch': 'sr.eta.incident', 'Viết lại': 'sr.eta.rewrite',
}

/** Reasons with a part of their own (a number, a date, or words a person typed, which stay as typed). */
const REASON_SHAPES: [RegExp, (m: RegExpExecArray) => [string, Record<string, string>]][] = [
  [/^Gửi báo giá v(\d+)$/, (m) => ['sr.quoteSent', { v: m[1] }]],
  [/^Khách duyệt báo giá v(\d+)$/, (m) => ['sr.quoteApproved', { v: m[1] }]],
  [/^Máy trạm báo (\S+)$/, (m) => ['sr.station', { event: m[1] }]],
  [/^Máy trạm mở lần viết (\S+)$/, (m) => ['sr.runOpened', { run: m[1] }]],
  [/^Quá hạn đặt cọc \((\d+) ngày sau khi duyệt báo giá\)$/, (m) => ['sr.depositLate', { days: m[1] }]],
  [/^(Lịch sản xuất|Đổi lịch sản xuất|Sự cố, xếp lại lịch|Viết lại): dự kiến giao (\S+)$/, (m) => [ETA_KIND[m[1]], { date: m[2] }]],
  [/^Hãng (.+?) \((.*?)\) dự kiến giao (\S+)$/, (m) => ['sr.eta.carrier', { carrier: m[1], service: m[2], date: m[3] }]],
  [/^Sự cố: ([\s\S]*)$/, (m) => ['sr.incident', { text: m[1] }]],
  [/^QC không đạt: ([\s\S]*)$/, (m) => ['sr.qcFailed', { text: m[1] }]],
  [/^Khách yêu cầu viết lại: ([\s\S]*)$/, (m) => ['sr.rewriteAsked', { text: m[1] }]],
  [/^Khách huỷ đơn(?: \([A-Z0-9_]+\))?: ([\s\S]*)$/, (m) => ['sr.cancelCustomer', { text: m[1] }]],
  [/^Xưởng huỷ đơn(?: \([A-Z0-9_]+\))?: ([\s\S]*)$/, (m) => ['sr.cancelWorkshop', { text: m[1] }]],
  [/^Quản lý đóng đơn: ([\s\S]*)$/, (m) => ['sr.closedByManager', { text: m[1] }]],
  [/^Tự huỷ: ([\s\S]*)$/, (m) => ['sr.autoCancel', { text: m[1] }]],
  [/^Giao không thành công, chuyển sang nhận tại xưởng: ([\s\S]*)$/, (m) => ['sr.toPickup', { text: m[1] }]],
  [/^[ĐđD]ơn bị huỷ: ([\s\S]*)$/, (m) => ['sr.orderCancelled', { text: m[1] }]],
  [/^Dùng thêm khi viết \(hỏng (\d+)\)$/, (m) => ['sr.stock.extra', { n: m[1] }]],
  [/^Trả giấy thừa khi viết xong \(hỏng (\d+)\)$/, (m) => ['sr.stock.back', { n: m[1] }]],
  [/^Quyết toán giấy job (\S+) \(hỏng (\d+)\)$/, (m) => ['sr.stock.settle', { status: m[1], n: m[2] }]],
  [/^Trả giấy: job huỷ trước khi chuẩn bị \(([\s\S]*)\)$/, (m) => ['sr.stock.cancelled', { text: m[1] }]],
  [/^Xoá cùng bút (\S+)$/, (m) => ['sr.stock.withPen', { code: m[1] }]],
  [/^huỷ lịch: ([\s\S]*)$/, (m) => ['sr.stock.unschedule', { text: m[1] }]],
  [/^đổi lịch: ([\s\S]*)$/, (m) => ['sr.stock.reschedule', { text: m[1] }]],
  [/^Robot chuyển sang (\S+)$/, (m) => ['sr.robotTo', { status: m[1] }]],
]

/**
 * The reason of an order's status change. The backend's fixed sentences are worded in the language in use; what a person
 * typed (a cancel reason, a QC note) stays as typed. A reason that matches nothing was typed by a person and is shown as is.
 */
export function statusReason(t: TFn, lang: Lang, reason: string): string {
  if (lang === 'vi' || !reason) return reason
  const exact = REASON_EXACT[reason.trim()]
  if (exact) return t(exact)
  for (const [shape, word] of REASON_SHAPES) {
    const m = shape.exec(reason.trim())
    if (m) {
      const [key, vars] = word(m)
      // a reason may hold another one ("paper returned: job cancelled (schedule removed: ...)")
      return t(key, vars.text ? { ...vars, text: statusReason(t, lang, vars.text) } : vars)
    }
  }
  return reason
}
