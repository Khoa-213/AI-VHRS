import { ChatCircleDots, Check } from '@phosphor-icons/react'
import { useCallback, useState } from 'react'
import Page from '../../components/layout/Page'
import OrderPreview from '../../components/ui/OrderPreview'
import ProductViewer from '../../components/ui/ProductViewer'
import { OrderTimeline, SpecRows } from '../../components/ui/OrderParts'
import { ORDER_HREF } from '../../constants'
import { STATUS_COLOR, STATUS_STEP, STEP_KEYS } from '../../constants/orderStatus'
import { useAsync } from '../../hooks/useAsync'
import { useLang, useLocale, useT, useTn } from '../../i18n'
import { Link, navigate, orderPath } from '../../router/router'
import {
  HAS_PRODUCT_PHOTOS, WAITING, acceptProduct, approveQuotation, cancelOrder, decidePrivacy, getInks, getOrder, getPapers, getPens,
  getPrivacyPolicy, getProductPhotos, getQuotation, orderErrorKey, requestRewrite, type Order, type RewriteReason,
  errText } from '../../services/orders'
import type { Job } from '../../services/async'
import { fmt } from '../../utils/format'
import { WORKSHOP_TZ } from '../../utils/pickupSlots'
import { openChat } from '../../store/chatDock'
import { useOnNotification } from '../../store/notifications'
import PaidOrderPanel from './PaidOrderPanel'
import StrayMoney from './StrayMoney'
import PrivacyDialog from './PrivacyDialog'
import FulfillmentStatus from './FulfillmentStatus'
import ReviewPanel from './ReviewPanel'
import ShowcaseConsent from './ShowcaseConsent'
import SheetDesk from './SheetDesk'
import { PenCard } from '../create-order/PenShelf'
import { InkCard } from '../create-order/InkShelf'
import './order.css'

/** Statuses from the first payment step on: an order in one of them can have payments, so it can have money to send back. */
const HAS_PAYMENTS = ['AWAITING_DEPOSIT', 'CONFIRMED', 'AWAITING_ACCEPTANCE', 'AWAITING_FINAL_PAYMENT', 'READY_TO_DELIVER', 'DELIVERING', 'COMPLETED', 'CANCELLED']

const HAS_QUOTE = ['QUOTED', 'AWAITING_DEPOSIT', 'CONFIRMED']
const DELIVERY_MOVING = ['READY_TO_DELIVER', 'DELIVERING']
// The acceptance step is closed on the server (auto-accepted, rewrite already asked), so the page must catch up.
const RELOAD_ON = ['STATE_CONFLICT', 'ACCEPTANCE_CLOSED', 'ORDER_NOT_AWAITING_ACCEPTANCE', 'REWRITE_LIMIT_REACHED', 'SKETCH_VERSION_STALE']

export default function OrderReview({ id }: { id: string | null }) {
  const t = useT()
  const tn = useTn()
  const locale = useLocale()
  const language = useLang()
  const orderId = Number(id)
  // Statuses that move on their own (the workshop works, the payment lands) are checked every 20 seconds.
  // Also while the workshop or the carrier moves a delivery on (ready, on its way, delivered): the customer does nothing there.
  const q = useAsync(() => getOrder(orderId), [orderId], (o) => (o && (WAITING.includes(o.status) || DELIVERY_MOVING.includes(o.status)) ? 20000 : undefined))
  const order = q.data
  // A notification (status moved, quotation sent, refund sent...) means the order may have changed: ask again.
  useOnNotification(useCallback((n) => { if (n.orderId === orderId) void q.reload() }, [orderId, q.reload]))
  const status = order?.status

  const papers = useAsync(getPapers, [])
  const pens = useAsync(() => getPens(), [])
  const inks = useAsync(() => (order?.penId ? getInks(order.penId) : Promise.resolve([])), [order?.penId])
  const quote = useAsync(() => (status && HAS_QUOTE.includes(status) ? getQuotation(orderId) : Promise.resolve(null)), [orderId, status])
  // The policy is read and agreed to right above the deposit button, both before the quotation (AWAITING_PRIVACY) and on it.
  const policy = useAsync(() => (status === 'AWAITING_PRIVACY' || status === 'QUOTED' ? getPrivacyPolicy(language, t) : Promise.resolve(null)), [status, language])
  const currentPolicy = policy.data?.language === language ? policy.data : null
  // Once the technician submits, the order shows the real photos of the written product, not the customer's input.
  const product = useAsync(() => (status && HAS_PRODUCT_PHOTOS.includes(status) ? getProductPhotos(orderId) : Promise.resolve(null)), [orderId, status])

  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [panel, setPanel] = useState<'' | 'cancel' | 'decline' | 'rewrite'>('')
  const [reason, setReason] = useState<RewriteReason>('WORKSHOP_ERROR')
  const [text, setText] = useState('')
  const [option, setOption] = useState<number | null>(null)
  const [policyOpen, setPolicyOpen] = useState(false)
  // Ticked only from the policy dialog, after reading it to the end; the deposit button waits for it.
  const [agreed, setAgreed] = useState(false)

  const run = async (job: Job, after?: () => void) => {
    if (busy) return
    setBusy(true)
    setErr('')
    try {
      await job()
      setPanel('')
      setText('')
      after?.()
      await q.reload()
    } catch (e) {
      setErr(orderErrorKey(e))
      if (RELOAD_ON.includes((e as { code?: string }).code ?? '')) await Promise.all([q.reload(), product.reload()])
    } finally {
      setBusy(false)
    }
  }

  if (!id || Number.isNaN(orderId) || (q.error && !order)) {
    return (
      <Page label="Order" width={720}>
        <div className="vh-panel" style={{ alignItems: 'flex-start' }}>
          <span className="vh-eyebrow">{t('np.eyebrow')}</span>
          <h1 className="vh-h1">{t('np.title')}</h1>
          <p className="vh-lede">{q.error ? errText(t, orderErrorKey(q.error)) : t('np.lede')}</p>
          <Link to={ORDER_HREF} className="vh-btn vh-btn--primary">{t('np.cta')}</Link>
        </div>
      </Page>
    )
  }
  if (!order || !status) {
    return (
      <Page label="Order" width={720}>
        <p className="vh-lede" role="status">{t('co.loading')}</p>
      </Page>
    )
  }

  const quotation = quote.data
  const productPhotos = product.data?.photos ?? []
  const multi = (quotation?.options.length ?? 0) > 1
  const chosen = multi ? (option ?? quotation?.chosenOption ?? quotation?.options[0]?.option ?? null) : null
  const quoteTotal = multi ? (quotation?.options.find((o) => o.option === chosen)?.total ?? 0) : (quotation?.finalTotal ?? 0)
  const minPct = quotation?.minDepositPct ?? 50
  // The deposit is fixed at 50%, or the quotation's minimum when that is higher; the customer does not choose it.
  const depositPct = Math.min(100, Math.max(50, minPct))
  const depositNow = Math.round((quoteTotal * depositPct) / 100)
  const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(locale, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }) : '–')
  const daysLeft = quotation?.validUntil ? Math.max(0, Math.ceil((new Date(quotation.validUntil).getTime() - Date.now()) / 864e5)) : null

  const paper = papers.data?.find((p) => p.id === order.paperId)
  const pen = pens.data?.find((p) => p.id === order.penId)
  const ink = inks.data?.find((i) => i.id === order.inkId)
  const money = (o: Order) =>
    o.total !== null ? fmt(o.total)
    : o.estMax !== null ? (o.estMin === o.estMax ? fmt(o.estMax) : `${fmt(o.estMin ?? 0)} – ${fmt(o.estMax)}`)
    : '–'

  const text0 = order.inputs.find((i) => i.kind === 'TEXT_CONTENT')?.text?.trim()
  const photos = order.inputs.filter((i) => i.kind === 'ORIGINAL_IMAGE').length
  const content = text0 ? (text0.length > 48 ? text0.slice(0, 48) + '…' : text0) : photos ? t(photos === 1 ? 'co.sum.photo' : 'co.sum.photos', { n: photos }) : order.inputs.some((i) => i.kind === 'CANVAS') ? t('dr.drawing') : '–'

  const rows = [
    { k: t('ov.type'), v: t(`ot.${order.type}`) },
    { k: t('or.contentRow'), v: content },
    ...(order.type === 'OT1_COPY_RESTORE' ? [{ k: t('co.mode.title'), v: t(order.restorationMode === 'ASSISTED' ? 'co.mode.assisted' : 'co.mode.faithful') }] : []),
    { k: t('or.paper'), v: order.workshopSuggest && !paper ? t('co.sum.suggest') : paper ? tn(paper.name) : '–', swatch: paper?.toneHex ?? (paper ? '#fbfaf5' : undefined) },
    // Pointing at the pen or the ink shows it as the shelf of Create Order does: the pen writes its line, the ink drops.
    { k: t('or.pen'), v: pen ? tn(pen.name) : '–', peek: pen ? <PenCard widthMm={pen.strokeWidthMm} badge={`${pen.strokeWidthMm} mm`} /> : undefined },
    { k: t('or.ink'), v: ink ? tn(ink.name) : '–', swatch: ink?.hex ?? undefined, peek: ink ? <InkCard hex={ink.hex} /> : undefined },
    { k: t('or.qty'), v: String(order.quantity) },
    ...(order.note ? [{ k: t('co.sum.note'), v: order.note }] : []),
    { k: t(order.total !== null ? 'or.total' : 'ov.estimate'), v: money(order) },
    ...(order.eta ? [{ k: t('ov.eta'), v: day(order.eta) }] : []),
    ...(order.deliveryMethod ? [{
      k: t('dl.row'),
      v: order.deliveryMethod === 'DELIVERY'
        ? t('dl.rowDelivery', { carrier: order.shippingCarrier ?? '–' })
        : t('dl.rowPickup', {
          when: order.pickupStart
            ? new Date(order.pickupStart).toLocaleString(locale, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: WORKSHOP_TZ })
            : '–',
        }),
    }] : []),
  ]

  const confirmBox = (label: string, onSend: () => void, danger = false) => (
    <div className="vh-stack" style={{ gap: 10 }}>
      <label className="vh-label" htmlFor="ov-reason">{label}</label>
      <textarea id="ov-reason" className="vh-textarea" rows={3} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="or-actions">
        <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={() => { setPanel(''); setText('') }}>{t('ov.back')}</button>
        <button className={`vh-btn vh-btn--md ${danger ? 'vh-btn--white' : 'vh-btn--primary'}`} disabled={busy || !text.trim()} onClick={onSend}>
          {t('ov.cancelConfirm')}
        </button>
      </div>
    </div>
  )

  const [consentBefore, consentAfter = ''] = t('ov.consent').split('{link}')
  const consent = (
    <div className={`ov-consent${agreed ? ' on' : ''}`}>
      <button type="button" role="checkbox" aria-checked={agreed} aria-label={t('ov.consentLabel')} className="ov-check"
        disabled={busy || !currentPolicy} onClick={() => (agreed ? setAgreed(false) : setPolicyOpen(true))}>
        {agreed && <Check size={14} weight="bold" aria-hidden />}
      </button>
      <span>{consentBefore}<button type="button" className="vh-link ov-consent-link" disabled={!currentPolicy} onClick={() => setPolicyOpen(true)}>{t('ov.privacyTitle')}</button>{consentAfter}</span>
      {!!policy.error && <p className="lg-error" role="alert">{policy.error instanceof Error && policy.error.message === 'err.policyTranslation' ? t('err.policyTranslation') : errText(t, orderErrorKey(policy.error))}</p>}
      {policyOpen && currentPolicy && (
        <PrivacyDialog
          key={`${language}:${currentPolicy.version}`}
          policy={currentPolicy}
          busy={busy}
          agreeLabel={t('ov.privacyAgreeRead')}
          declineLabel={t(status === 'AWAITING_PRIVACY' ? 'ov.decline' : 'common.close')}
          onClose={() => setPolicyOpen(false)}
          onDecline={() => { setPolicyOpen(false); if (status === 'AWAITING_PRIVACY') setPanel('decline') }}
          onAgree={() => status === 'AWAITING_PRIVACY'
            // The backend shows the quotation only after the policy is accepted: record it, then the quotation loads.
            ? void run(() => decidePrivacy(orderId, true), () => { setAgreed(true); setPolicyOpen(false) })
            : (setAgreed(true), setPolicyOpen(false))}
        />
      )}
    </div>
  )

  const cancelBlock = panel === 'cancel'
    ? confirmBox(t('ov.cancelReason'), () => void run(() => cancelOrder(orderId, text.trim())), true)
    : <button className="vh-link" onClick={() => { setPanel('cancel'); setText('') }}>{t('ov.cancel')}</button>

  return (
    <Page label="Order Review">
      <div className="ov">
        <div className="vh-head">
          <div className="vh-head-text">
            <span className="vh-eyebrow">{order.code} · <span style={{ color: STATUS_COLOR[status] }}>{t(`os.${status}`)}</span></span>
            <h1 className="vh-h1">{t(`ov.title.${status}`)}</h1>
          </div>
          {status !== 'CANCELLED' && status !== 'REJECTED' && <OrderTimeline labels={STEP_KEYS.map((k) => t(k))} idx={STATUS_STEP[status]} />}
        </div>

        <div className="vh-cols">
          <section className="vh-col" style={{ flex: '999 1 560px', gap: 20 }}>
            {productPhotos.length ? (
              <div className="vh-stack" style={{ gap: 6 }}>
                <span className="vh-label">{t('ov.productPhotos')}</span>
                <ProductViewer photos={productPhotos} />
                {product.data && <ShowcaseConsent orderId={order.id} value={product.data.showcaseConsent} />}
                {status === 'AWAITING_ACCEPTANCE' && product.data?.sketchUrl && (
                  <div className="vh-stack ov-compare" style={{ gap: 6 }}>
                    <span className="vh-label">{t('ov.compareSketch')}</span>
                    <img src={product.data.sketchUrl} alt={t('ov.compareSketchAlt')} />
                  </div>
                )}
              </div>
            ) : (
              <SheetDesk value={money(order) === '–' ? null : money(order)}
                postmark={order.submittedAt ? new Date(order.submittedAt).toLocaleDateString(locale, { day: '2-digit', month: '2-digit', year: 'numeric' }) : null}>
                <OrderPreview order={order} sketchUrls={quotation?.sketch?.imageUrls} inkColor={ink?.hex} paperTone={paper?.toneHex} paperFace={paper?.faceUrl} penMm={pen?.strokeWidthMm} viewer="customer" />
              </SheetDesk>
            )}

            {quotation?.sketch && (
              <div className="vh-stack" style={{ gap: 6 }}>
                <span className="vh-label">{t('ov.sketch', { v: quotation.sketch.version })}</span>
                {quotation.sketch.approachNote && <p className="or-copy">{quotation.sketch.approachNote}</p>}
                {quotation.sketch.redrawnParts > 0 && <p className="or-copy">{t('ov.redrawn', { n: quotation.sketch.redrawnParts })}</p>}
                {quotation.sketch.estimatedWritingSec !== null && (
                  <p className="or-copy">{t('ov.writingTime', { min: Math.max(1, Math.round(quotation.sketch.estimatedWritingSec / 60)) })}</p>
                )}
              </div>
            )}

            {status === 'QUOTED' && quotation && (
              <div className="vh-stack" style={{ gap: 14 }}>
                <span className="vh-label">{t('ov.quote', { v: quotation.version })}</span>
                {multi && (
                  <div className="ov-opts" role="radiogroup" aria-label={t('ov.options')}>
                    {quotation.options.map((o) => (
                      <button key={o.option} role="radio" aria-checked={o.option === chosen} className={`ov-opt${o.option === chosen ? ' on' : ''}`} onClick={() => setOption(o.option)}>
                        <span className="ov-opt-name">{t('ov.optionN', { n: o.option })}</span>
                        <span className="ov-opt-sub">{o.paper} · {o.pen} · {o.ink}</span>
                        <span className="vh-mono">{fmt(o.total)}</span>
                      </button>
                    ))}
                  </div>
                )}
                <div className="vh-rows">
                  {quotation.lines.filter((l) => !multi || l.option === chosen).map((l, i) => (
                    <div key={i} className="vh-row">
                      <span>{l.item}{l.calc ? <small className="ov-calc"> {l.calc}</small> : null}</span>
                      <span className="vh-mono">{fmt(l.amount)}</span>
                    </div>
                  ))}
                </div>
                <p className="or-copy">{quotation.note}</p>
              </div>
            )}
          </section>

          <aside className="vh-aside">
            <div className="ov-rail-body">
              <span className="ov-rail-title">{t('or.details')}</span>
              <SpecRows rows={rows} />
              {status !== 'DRAFT' && (
                <button type="button" className="vh-btn vh-btn--ghost vh-btn--sm ov-ask" onClick={() => openChat(order.id)}>
                  <ChatCircleDots size={18} aria-hidden />
                  {t('cd.askAbout')}
                </button>
              )}

              {err && <p className="lg-error" role="alert">{errText(t, err)}</p>}

              {status === 'DRAFT' && (
                <Link to={`/create-order/draft/${order.id}`} className="vh-btn vh-btn--primary">{t('dr.continue')}</Link>
              )}

              {status === 'SUBMITTED' && (
                <>
                  <div className="vh-callout vh-callout--amber ov-live"><b>{t('or.pendingTitle')}</b><span>{t('or.pendingBody')}</span></div>
                  {cancelBlock}
                </>
              )}

              {status === 'NEED_INFO' && (
                <>
                  <div className="vh-callout vh-callout--amber">
                    <b>{t('co.needInfo')}</b>
                    <span>{order.infoRequestNote ?? ''}</span>
                  </div>
                  <Link to={`/create-order/draft/${order.id}`} className="vh-btn vh-btn--primary">{t('ov.editOrder')}</Link>
                  {cancelBlock}
                </>
              )}

              {status === 'REJECTED' && (
                <>
                  <div className="vh-callout vh-callout--red">
                    <b>{t('or.rejectedTitle')}</b>
                    <span>{order.rejectReason ? t(`rr.${order.rejectReason}`) : t('or.noReason')}</span>
                    {order.rejectNote && <span>{order.rejectNote}</span>}
                  </div>
                  <Link to={ORDER_HREF} className="vh-btn vh-btn--primary">{t('or.newOrder')}</Link>
                </>
              )}

              {status === 'ACCEPTED' && (
                <div className="vh-callout vh-callout--teal"><b>{t('or.acceptedTitle')}</b><span>{t('ov.acceptedBody')}</span></div>
              )}

              {status === 'AWAITING_PRIVACY' && (
                <>
                  {consent}
                  <button className="vh-btn vh-btn--primary vh-btn--md" disabled>{t('ov.approve')}</button>
                  {panel === 'decline' ? (
                    <div className="vh-callout vh-callout--red">
                      <b>{t('ov.declineTitle')}</b>
                      <span>{t('ov.declineBody')}</span>
                      <div className="or-actions">
                        <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={() => setPanel('')}>{t('ov.back')}</button>
                        <button className="vh-btn vh-btn--white vh-btn--md" disabled={busy} onClick={() => void run(() => decidePrivacy(orderId, false))}>{t('ov.declineConfirm')}</button>
                      </div>
                    </div>
                  ) : (
                    <button className="vh-link" onClick={() => setPanel('decline')}>{t('ov.decline')}</button>
                  )}
                </>
              )}

              {status === 'QUOTED' && quotation && (
                <>
                  <div className="vh-rows">
                    <div className="vh-row vh-row--mono"><span style={{ fontFamily: 'inherit' }}>{t('ov.validUntil')}</span><span>{day(quotation.validUntil)}{daysLeft !== null ? ` · ${t('ov.daysLeft', { n: daysLeft })}` : ''}</span></div>
                    {quotation.eta && <div className="vh-row vh-row--mono"><span style={{ fontFamily: 'inherit' }}>{t('ov.eta')}</span><span>{day(quotation.eta)}</span></div>}
                  </div>
                  <div className="vh-stack" style={{ gap: 4 }}>
                    <span className="vh-label">{t('ov.depositPct', { pct: depositPct })}</span>
                    <span className="co-fine">{t('ov.depositRest')}</span>
                  </div>
                  <div className="vh-total-row">
                    <span>{t('or.depositDue')}</span>
                    <span style={{ fontSize: 24 }}>{fmt(depositNow)}</span>
                  </div>
                  {/* No "request changes" at this step (owner 2026-12-01): approve with the deposit, or cancel. */}
                  <>
                      {consent}
                      <button
                        className="vh-btn vh-btn--primary vh-btn--md"
                        disabled={busy || !agreed || (multi && chosen === null)}
                        onClick={() => void run(
                          () => approveQuotation(orderId, {
                            ...(multi && chosen !== null ? { option: chosen } : {}), deposit_pct: depositPct,
                            // the sketch on screen: the server answers SKETCH_VERSION_STALE if the workshop replaced it meanwhile
                            ...(quotation?.sketch?.id != null ? { sketch_id: quotation.sketch.id } : {}),
                          }),
                          () => navigate(orderPath(orderId, 'deposit')),
                        )}
                      >
                        {t('ov.approve')}
                      </button>
                      {quotation.pdfUrl && <a className="vh-link" href={quotation.pdfUrl} target="_blank" rel="noreferrer">{t('ov.pdf')}</a>}
                      {cancelBlock}
                  </>
                </>
              )}

              {status === 'AWAITING_DEPOSIT' && (
                <>
                  <div className="vh-total-row">
                    <span>{t('or.depositDue')}</span>
                    <span style={{ fontSize: 24 }}>{fmt(order.depositAmount ?? 0)}</span>
                  </div>
                  <Link to={orderPath(order.id, 'deposit')} className="vh-btn vh-btn--primary">{t('or.payDeposit')}</Link>
                  {cancelBlock}
                </>
              )}

              {status === 'AWAITING_ACCEPTANCE' && !product.data && product.error != null && (
                <div className="vh-callout vh-callout--red" role="alert">
                  <b>{t('ov.productLoadErr')}</b>
                  <span>{errText(t, orderErrorKey(product.error))}</span>
                  <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={product.loading} onClick={() => void product.reload()}>{t('ov.productRetry')}</button>
                </div>
              )}

              {status === 'AWAITING_ACCEPTANCE' && product.data && (
                <>
                  <div className="vh-callout vh-callout--teal">
                    <b>{t('ov.acceptTitle')}</b>
                    <span>{product.data.acceptanceDueAt ? t('ov.acceptBody', { date: day(product.data.acceptanceDueAt) }) : t('ov.acceptBodyNoDate')}</span>
                  </div>
                  {panel === 'rewrite' ? (
                    <div className="vh-stack" style={{ gap: 10 }}>
                      <div className="vh-stack" style={{ gap: 6 }} role="radiogroup" aria-label={t('ov.rewriteReason')}>
                        <span className="vh-label">{t('ov.rewriteReason')}</span>
                        {(['WORKSHOP_ERROR', 'DIFFERS_FROM_SKETCH'] as const).map((r) => (
                          <label key={r} className="or-copy" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                            <input type="radio" name="ov-rewrite" checked={reason === r} onChange={() => setReason(r)} />
                            {t(`ov.rewrite.${r}`)}
                          </label>
                        ))}
                      </div>
                      <label className="vh-label" htmlFor="ov-rewrite-note">{t('ov.rewriteNote')}</label>
                      <textarea id="ov-rewrite-note" className="vh-textarea" rows={3} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
                      <span className="co-fine">{t('ov.rewriteFree')}</span>
                      <div className="or-actions">
                        <button className="vh-btn vh-btn--ghost vh-btn--md" disabled={busy} onClick={() => { setPanel(''); setText('') }}>{t('ov.back')}</button>
                        <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || text.trim().length < 5} onClick={() => void run(() => requestRewrite(orderId, reason, text.trim()))}>
                          {t('ov.rewriteSend')}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                      {product.data.canAccept && (
                        <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy} onClick={() => void run(() => acceptProduct(orderId))}>{t('ov.acceptBtn')}</button>
                      )}
                      {product.data.canRewrite
                        ? <button className="vh-link" onClick={() => { setPanel('rewrite'); setText('') }}>{t('ov.rewriteBtn')}</button>
                        : <span className="co-fine">{t('ov.rewriteUsed')}</span>}
                    </>
                  )}
                </>
              )}

              {['CONFIRMED', 'AWAITING_FINAL_PAYMENT', 'READY_TO_DELIVER', 'DELIVERING', 'COMPLETED'].includes(status) && (
                <>
                  <div className="vh-callout vh-callout--green">
                    <b>{t('or.depositPaid', { status: t(`os.${status}`) })}</b>
                    <span>{t(`ps.${order.production}`)}</span>
                  </div>
                  {status === 'AWAITING_FINAL_PAYMENT' ? (
                    <Link to={orderPath(order.id, order.deliveryMethod ? 'payment' : 'delivery')} className="vh-btn vh-btn--primary">
                      {t(order.deliveryMethod ? 'fp.continue' : 'dl.choose')}
                    </Link>
                  ) : (
                    <span className="co-fine">{t('ov.contactWorkshop')}</span>
                  )}
                </>
              )}

              {/* Money that is not on the order (it comes back), from the first payment step on. The refund rows are listed by
                  the paid-order panel below where there is one, and here where there is none. */}
              {HAS_PAYMENTS.includes(status) && <StrayMoney order={order} withRefunds={status === 'AWAITING_DEPOSIT' || status === 'COMPLETED'} />}

              {['CONFIRMED', 'AWAITING_ACCEPTANCE', 'AWAITING_FINAL_PAYMENT', 'READY_TO_DELIVER', 'DELIVERING'].includes(status) && <PaidOrderPanel order={order} onChanged={q.reload} />}

              {['READY_TO_DELIVER', 'DELIVERING', 'COMPLETED'].includes(status) && <FulfillmentStatus order={order} onChanged={q.reload} />}

              {status === 'COMPLETED' && <ReviewPanel orderId={order.id} />}

              {status === 'CANCELLED' && (
                <>
                  <div className="vh-callout vh-callout--red"><b>{t('ov.cancelledTitle')}</b><span>{t('ov.cancelledBody')}</span></div>
                  <PaidOrderPanel order={order} onChanged={q.reload} />
                  <Link to={ORDER_HREF} className="vh-btn vh-btn--primary">{t('or.newOrder')}</Link>
                </>
              )}
            </div>
          </aside>
        </div>
      </div>
    </Page>
  )
}
