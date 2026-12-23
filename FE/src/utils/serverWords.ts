import type { Lang, TFn } from '../i18n'
import { fmt } from './format'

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

/** Vietnamese notification templates (`BE/app/domain/notification_messages.py`): the same words key the dictionaries. A longer variant comes before the shorter one it extends. */
const NOTIF_SHAPES: [string, string][] = [
  ["nf.rejected.t", "Đơn {code} chưa được nhận"],
  ["nf.rejected.b", "Rất tiếc, xưởng chưa thể nhận đơn {code}: {reason}."],
  ["nf.quoteExpired.t", "Báo giá đơn {code} đã hết hạn"],
  ["nf.quoteExpired.b", "Báo giá cho đơn {code} đã hết hạn và đơn được hủy."],
  ["nf.quoted.t", "Đơn {code} đã có báo giá"],
  ["nf.quoted.b", "Đơn {code} đã có phác thảo và báo giá {total} (chưa gồm phí giao hàng)."],
  ["nf.etaLater.t", "Đơn {code} dời ngày giao"],
  ["nf.etaLater.b", "Thời gian giao dự kiến của đơn {code} được dời sang {eta}. Lý do: {reason}."],
  ["nf.etaChanged.t", "Đơn {code} đổi ngày giao"],
  ["nf.etaChanged.b", "Thời gian giao dự kiến của đơn {code} đổi thành {eta}. Lý do: {reason}."],
  ["nf.done.t", "Sản phẩm đơn {code} đã hoàn thành"],
  ["nf.done.b", "Sản phẩm của đơn {code} đã hoàn thành. Vui lòng xem ảnh và nghiệm thu."],
  ["nf.delivering.t", "Đơn {code} đang được giao"],
  ["nf.delivering.b", "Đơn {code} đang được giao. Mã vận đơn: {waybill}."],
  ["nf.depositPaid.t", "Đã nhận tiền cọc đơn {code}"],
  ["nf.depositPaid.b", "Xưởng đã nhận {amount} tiền cọc cho đơn {code} và sẽ xếp lịch sản xuất."],
  ["nf.finalPaid.t", "Đã thanh toán đơn {code}"],
  ["nf.finalPaid.b", "Xưởng đã nhận khoản thanh toán cuối của đơn {code}."],
  ["nf.cancelled.t", "Đơn {code} đã huỷ"],
  ["nf.cancelledRefund.b", "Đơn {code} đã được huỷ. Số tiền được hoàn: {refund_amount}."],
  ["nf.cancelled.b", "Đơn {code} đã được huỷ."],
  ["nf.payBack.t", "Khoản tiền của đơn {code} sẽ được hoàn lại"],
  ["nf.payBack.b", "Xưởng đã nhận {amount} cho đơn {code} qua một giao dịch không còn hiệu lực (giao dịch đã đóng, sai số tiền, hoặc đơn không còn chờ khoản này). Khoản tiền này không được tính vào đơn và xưởng sẽ hoàn lại cho bạn. Xưởng có thể liên hệ để xin thông tin tài khoản nhận hoàn."],
  ["nf.refunding.t", "Đang hoàn tiền đơn {code}"],
  ["nf.refunding.b", "Xưởng đang xử lý hoàn {amount} cho đơn {code}."],
  ["nf.refunded.t", "Đã hoàn tiền đơn {code}"],
  ["nf.refunded.b", "Xưởng đã hoàn {amount} cho đơn {code}."],
  ["nf.waybill.t", "Đơn {code} đã có vận đơn"],
  ["nf.waybill.b", "Đơn {code} đã được tạo vận đơn {waybill} và chờ hãng tới lấy."],
  ["nf.completed.t", "Đơn {code} đã hoàn tất"],
  ["nf.completed.b", "Đơn {code} đã hoàn tất. Cảm ơn bạn đã sử dụng dịch vụ."],
  ["nf.depositLate.t", "Đơn {code} đã huỷ do quá hạn cọc"],
  ["nf.depositLate.b", "Đơn {code} đã được huỷ vì chưa đặt cọc trong {days} ngày sau khi duyệt báo giá."],
  ["nf.acceptRemind.t", "Nhắc nghiệm thu đơn {code}"],
  ["nf.acceptRemind.b", "Sản phẩm của đơn {code} đang chờ bạn nghiệm thu. Đơn sẽ tự nghiệm thu lúc {due_at} nếu bạn không phản hồi."],
  ["nf.finalRemind.t", "Nhắc thanh toán phần còn lại của đơn {code}"],
  ["nf.finalRemind.b", "Sản phẩm của đơn {code} đã xong và đang chờ bạn thanh toán phần còn lại (đã {days} ngày). Vui lòng thanh toán để xưởng giao hàng."],
  ["nf.toPickup.t", "Đơn {code}: nhận hàng tại xưởng"],
  ["nf.toPickup.b", "Hãng vận chuyển giao đơn {code} không thành công. Xưởng đang giữ sản phẩm; bạn vui lòng nhắn xưởng để hẹn giờ đến nhận."],
  ["nf.finalLate.t", "Đơn {code} chờ thanh toán cuối quá lâu"],
  ["nf.finalLate.b", "Đơn {code} đã chờ khách thanh toán phần còn lại {days} ngày. Cần Quản lý quyết định: liên hệ khách hoặc đóng đơn."],
  ["nf.pickLate.t", "Đơn {code} chưa được nhận tại xưởng"],
  ["nf.pickLate.b", "Đơn {code} đã chờ khách đến nhận {days} ngày. Quản lý hãy liên hệ khách để xác minh lại đơn, rồi ghi kết quả liên lạc ở trang đơn."],
  ["nf.pickLateAgain.t", "Nhắc lại: đơn {code} chưa được nhận tại xưởng"],
  ["nf.pickLateAgain.b", "Đơn {code} đã chờ khách đến nhận {days} ngày và chưa có kết quả liên lạc. Quản lý hãy liên hệ khách rồi ghi kết quả ở trang đơn."],
  ["nf.lastCall.t", "Đơn {code}: hạn chót nhận hàng {last_day}"],
  ["nf.lastCall.b", "Xưởng đã liên hệ với bạn về đơn {code} đang chờ nhận tại xưởng. Vui lòng đến nhận trước {last_day}. Sau thời điểm này đơn sẽ bị huỷ và không hoàn tiền."],
  ["nf.lastCallNoAnswer.b", "Xưởng đã gọi nhưng chưa liên lạc được với bạn về đơn {code} đang chờ nhận tại xưởng. Vui lòng đến nhận hoặc liên hệ xưởng trước {last_day}. Sau thời điểm này đơn sẽ bị huỷ và không hoàn tiền."],
  ["nf.pickExpired.t", "Đơn {code} đã huỷ vì quá hạn nhận hàng"],
  ["nf.pickExpired.b", "Đơn {code} đã bị huỷ vì không được nhận tại xưởng trước hạn chót xưởng đã thông báo. Khoản đã thanh toán không được hoàn. Liên hệ xưởng nếu bạn cần hỗ trợ."],
  ["nf.pickExpiredWs.t", "Đơn {code} đã tự huỷ vì quá hạn nhận"],
  ["nf.pickExpiredWs.b", "Đơn {code} đã tự huỷ: khách không đến nhận tại xưởng trước hạn chót. Không có khoản hoàn nào được mở; sản phẩm còn ở xưởng."],
  ["nf.switch.t", "Cấu hình hệ thống đã đổi: {label}"],
  ["nf.switch.b", "{by} đã đổi \"{label}\" thành {value}. Lý do: {reason}."],
  ["nf.aiOut.t", "Ngân sách AI đã hết ({percent}%)"],
  ["nf.aiNear.t", "Chi phí AI đã chạm {percent}% ngân sách"],
  ["nf.aiOut.b", "Chi phí AI ước tính từ {since} là {spent} USD trên ngân sách {budget} USD. Mọi lần gọi AI ngoài (trợ lý chat, đọc chữ, kiểm ảnh) đang bị chặn cho tới khi tăng ngân sách hoặc đổi ngày bắt đầu tính trong Tham số hệ thống. Đây là số ước tính, hãy đối chiếu với trang Billing của nhà cung cấp."],
  ["nf.aiNear.b", "Chi phí AI ước tính từ {since} là {spent} USD trên ngân sách {budget} USD. Đây là số ước tính, hãy đối chiếu với trang Billing của nhà cung cấp."],
  ["nf.message.t", "Tin nhắn mới về đơn {code}"],
  ["nf.message.b", "Bạn có tin nhắn mới về đơn {code}."],
  ["nf.styleOk.t", "Bộ nét \"{name}\" đã được duyệt"],
  ["nf.styleOk.b", "Xưởng đã duyệt bộ nét \"{name}\" ({coverage}% chữ). Khi tạo đơn, chọn nó ở mục \"Viết bằng\" để robot viết bằng chính nét chữ của bạn."],
  ["nf.styleNo.t", "Bộ nét \"{name}\" cần viết lại"],
  ["nf.styleNo.b", "Xưởng chưa nhận bộ nét \"{name}\": {reason}. Mở bộ nét để sửa các ô được nêu rồi gửi lại."],
  ["nf.msgUnclaimed.t", "Tin nhắn ở đơn chưa có Staff: {code}"],
  ["nf.msgUnclaimed.b", "Khách của đơn {code} nhắn tin nhưng đơn chưa có Staff phụ trách."],
  ["nf.styleSub.t", "Bộ nét mới chờ duyệt: {name}"],
  ["nf.styleSub.b", "Khách vừa gửi bộ nét \"{name}\" ({coverage}% chữ). Xem ở Danh mục > Bộ nét."],
  ["nf.refundDue.t", "Cần hoàn tiền đơn {code}"],
  ["nf.orphanRefund.b", "Đơn {code} nhận {amount} qua một giao dịch không còn hiệu lực. Khoản này không tính vào đơn: mở trang Hoàn tiền để hoàn cho khách."],
  ["nf.refundCancelled.b", "Đơn {code} đã huỷ, cần hoàn {amount} cho khách."],
  ["nf.ready.t", "Đơn {code} sẵn sàng giao"],
  ["nf.ready.b", "Khách đã thanh toán đủ, đơn {code} sẵn sàng giao."],
  ["nf.accepted.t", "Khách nghiệm thu đơn {code}"],
  ["nf.accepted.b", "Khách đã nghiệm thu sản phẩm của đơn {code}."],
  ["nf.autoAccepted.t", "Đơn {code} tự nghiệm thu"],
  ["nf.autoAccepted.b", "Đơn {code} được tự nghiệm thu do khách không phản hồi đúng hạn."],
  ["nf.rewrite.t", "Khách yêu cầu viết lại đơn {code}"],
  ["nf.rewrite.b", "Khách yêu cầu viết lại đơn {code} ({reason_code}). Cần xếp lịch lại."],
  ["nf.shipIssue.t", "Vận đơn đơn {code} gặp sự cố"],
  ["nf.shipIssueWhy.b", "Vận đơn của đơn {code} {ship}. Lý do: {reason}."],
  ["nf.shipIssue.b", "Vận đơn của đơn {code} {ship}."],
  ["nf.qcFail.t", "QC không đạt: đơn {code}"],
  ["nf.qcFail.b", "Sản phẩm của đơn {code} không đạt QC, cần xếp lịch viết lại."],
  ["nf.jobNew.t", "Việc mới: đơn {code}"],
  ["nf.jobNew.b", "Bạn được giao viết đơn {code} lúc {slot_start}."],
  ["nf.jobOff.t", "Huỷ việc: đơn {code}"],
  ["nf.jobOff.b", "Đơn {code} đã huỷ, job sản xuất của bạn cho đơn này cũng được huỷ."],
  ["nf.safety.t", "Robot dừng an toàn: đơn {code}"],
  ["nf.safety.b", "Job của đơn {code} dừng vì {event}."],
  ["nf.redCleared.t", "Kỹ thuật viên đã tự đóng cảnh báo đỏ: robot {robot}"],
  ["nf.redClearedJob.b", "{tech} đã đóng cảnh báo đỏ {alert_code} ({title}) của robot {robot} lúc {at}, job của đơn {code}. Ghi chú: {note}. Robot được phép chạy lại; kiểm tra lại khi cần."],
  ["nf.redCleared.b", "{tech} đã đóng cảnh báo đỏ {alert_code} ({title}) của robot {robot} lúc {at}. Ghi chú: {note}. Robot được phép chạy lại; kiểm tra lại khi cần."],
  ["nf.review.t", "Khách đánh giá đơn {code}"],
  ["nf.review.b", "Khách đã đánh giá đơn {code}: {rating}/5 sao."],
  ["nf.assigned.t", "Bạn được giao đơn {code}"],
  ["nf.assigned.b", "Quản lý đã giao đơn {code} cho bạn phụ trách."],
  ["nf.snapFail.t", "Đơn {code} đã cọc nhưng chưa khoá được gói sản xuất"],
  ["nf.snapFail.b", "Khách đã đặt cọc đơn {code} nhưng hệ thống không khoá được gói sản xuất ({reason}). Đơn chưa xếp lịch được cho tới khi xử lý: kiểm tra phác thảo chốt, dòng xác thực và khoá ký, rồi xếp lịch lại."],
  ["nf.incident.t", "Sự cố: đơn {code}"],
  ["nf.incident.b", "Kỹ thuật viên báo sự cố khi viết đơn {code}."],
  ["nf.addPhone.t", "Thêm số điện thoại cho tài khoản"],
  ["nf.addPhone.b", "Tài khoản của bạn chưa có số điện thoại. Hãy thêm số ở Tài khoản > Hồ sơ rồi xác minh bằng mã SMS, để xưởng liên hệ khi cần và để bạn lấy lại mật khẩu bằng SMS khi quên."],
  ["nf.verifyPhone.t", "Xác minh số điện thoại"],
  ["nf.verifyPhone.b", "Số điện thoại {phone} chưa được xác minh. Vào Tài khoản > Hồ sơ, bấm Xác minh và nhập mã 6 số gửi qua SMS. Chỉ số đã xác minh mới dùng được để lấy lại mật khẩu."],
  ["nf.update.t", "Cập nhật đơn {code}"],
  ["nf.update.b", "Đơn {code} có cập nhật mới ({event_code})."],
]

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const NOTIF_RES: [string, RegExp][] = NOTIF_SHAPES.map(([key, vi]) => [key, new RegExp(
  '^' + vi.split(/(\{\w+\})/).map((part) => {
    const v = /^\{(\w+)\}$/.exec(part)
    return v ? (v[1] === 'code' ? '(?<code>\\S*)' : `(?<${v[1]}>.+?)`) : escapeRe(part)
  }).join('') + '$', 's')])

/** Fixed words the backend puts inside a notification (default reasons, carrier states, robot stops). */
const NOTIF_WORDS: Record<string, string> = {
  'không có lý do': 'nf.noReason', 'không có': 'nf.none', 'không ghi': 'nf.notWritten', 'của bạn': 'nf.yourPhone',
  'giao không thành công': 'nf.ship.FAILED', 'bị hoàn về': 'nf.ship.RETURNED', 'đang hoàn về': 'nf.ship.RETURNING',
  'thất lạc': 'nf.ship.LOST', 'bị huỷ': 'nf.ship.CANCELLED',
  'quá lực': 'nf.event.FORCE_LIMIT', 'dừng khẩn cấp': 'nf.event.EMERGENCY_STOP', 'dừng an toàn': 'nf.event.SAFETY_STOP',
}
const MONEY = new Set(['total', 'amount', 'refund_amount'])
const MOMENT = new Set(['due_at', 'slot_start', 'at', 'last_day'])
const WORDED = new Set(['reason', 'ship', 'event', 'phone'])

/** A value as the backend wrote it ("1.250.000đ", "05/01/2027", "14:30 05/01/2027"), worded for the language in use. */
function notifValue(t: TFn, lang: Lang, locale: string, name: string, v: string): string {
  if (WORDED.has(name) && NOTIF_WORDS[v]) return t(NOTIF_WORDS[v])
  if (name === 'reason') return statusReason(t, lang, v)
  if (MONEY.has(name) && /^[\d.]+đ$/.test(v)) return fmt(Number(v.replace(/\D/g, '')))
  const d = /^(?:(\d\d):(\d\d) )?(\d\d)\/(\d\d)\/(\d{4})$/.exec(v)
  if (d && (name === 'eta' || MOMENT.has(name))) {
    const at = new Date(+d[5], +d[4] - 1, +d[3], d[1] ? +d[1] : 0, d[2] ? +d[2] : 0)
    return d[1]
      ? at.toLocaleString(locale, { day: 'numeric', month: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' })
      : at.toLocaleDateString(locale)
  }
  return v
}

/** One line of a notification (title or body) in the language in use; an Admin announcement or an unknown line stays as written. */
function notifLine(t: TFn, lang: Lang, locale: string, line: string): string {
  for (const [key, re] of NOTIF_RES) {
    const m = re.exec(line)
    if (!m) continue
    const vars: Record<string, string> = {}
    for (const [name, v] of Object.entries(m.groups ?? {})) vars[name] = notifValue(t, lang, locale, name, v)
    return t(key, vars)
  }
  return line
}

/** A notification's title and body. The backend stores them in Vietnamese; Admin announcements are shown as written. */
export function notifText(t: TFn, lang: Lang, locale: string, n: { msgCode: string | null; title: string; body: string }): { title: string; body: string } {
  if (lang === 'vi' || n.msgCode === 'ANNOUNCE') return { title: n.title, body: n.body }
  return { title: notifLine(t, lang, locale, n.title), body: notifLine(t, lang, locale, n.body) }
}
