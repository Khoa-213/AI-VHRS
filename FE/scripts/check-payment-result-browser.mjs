// Real Edge DOM test of the payment result page (/payment/result), with every API call intercepted (no backend, no gateway,
// no money). Review 2026-11-29: the page used to read "payment received" for ANY order not waiting for a payment (a cancelled
// one included), "payment failed, no money was taken" for a transaction that was merely closed (also when money HAD arrived
// on it), and "the order will update by itself" while the money sat on an old link that never pays the order.
// Covers each of those, and that the ordinary results are unchanged. Run `npm run build` first.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, mkdtemp, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { closeBrowserOnStop } from './close-browser-on-stop.mjs'

// Answering a request the page dropped while it navigated ("Invalid InterceptionId"), or one still pending when the browser
// closed at the end ("CDP timeout: Fetch.*"), is not a failure of the screen, so it must not stop the check (CI 2026-12-07).
const harmless = (e) => /Invalid InterceptionId|CDP timeout: Fetch\./.test(String(e?.message))
process.on('unhandledRejection', (e) => { if (!harmless(e)) throw e })
// An async WebSocket listener that rejects reaches Node as an uncaught exception, not as an unhandled rejection.
process.on('uncaughtException', (e) => { if (harmless(e)) return; console.error(e); process.exit(1) })

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const edge = process.env.TECH_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
assert.ok(existsSync(edge), 'Set TECH_BROWSER_PATH to an installed Chromium/Edge executable')
assert.ok(existsSync(join(root, 'dist/index.html')), 'Run npm run build first')
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-payment-result-browser-'))
const shots = process.env.PAY_RESULT_SHOTS || scratch
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-11-26T00:00:00Z'
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const NOTE = 'Ảnh hơi nghiêng; đã nắn lại trước khi dò nét.'

const state = { order: null, payments: [] }
const log = []
const order = (status) => ({
  id: 88, code: 'VH-PR-1', order_type: 'OT3_TEMPLATE', order_status: status, production_status: 'NOT_STARTED',
  paper_type_id: null, pen_type_id: null, ink_color_id: null, workshop_suggest_materials: false, quantity: 1, char_count: null,
  estimated_price_min: null, estimated_price_max: null, customer_note: null, info_request_note: null, reject_reason: null, reject_note: null,
  total_amount: '100000', deposit_amount: '50000', deposit_pct: '50', eta: null, last_saved_at: now, submitted_at: now, created_at: now, inputs: [], warnings: [],
})
let nextPay = 1
/** One payment of the order. `at`: seconds after the first, so "the newest" is unambiguous. */
const pay = (type, status, { refund = null, at = 0 } = {}) => ({
  id: nextPay++, order_id: 88, type, amount: '50000', deposit_pct: null, gateway: 'PAYOS', gateway_txn_id: 't' + nextPay, status, paid_at: null,
  created_at: new Date(Date.parse(now) + at * 1000).toISOString(), mode: 'MOCK', checkout_path: null, pay_url: null, pay_url_expires_at: null,
  qr_code: null, bank: null, needs_refund: !!refund, refund_state: refund, refund: null,
})

const server = createServer(async (req, res) => {
  try {
    const path = new URL(req.url, 'http://localhost').pathname
    const target = path.startsWith('/assets/') ? join(root, 'dist', path) : join(root, 'dist/index.html')
    assert.ok(resolve(target).startsWith(resolve(root, 'dist')))
    res.setHeader('Content-Type', ({ '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml' })[extname(target)] || 'text/html')
    res.end(await readFile(target))
  } catch { res.statusCode = 404; res.end() }
})
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
const port = server.address().port
let browser, ws
const errors = []

/** The fake backend: [body, status, mime]. */
function answer(method, host, path) {
  if (path === '/me') return [{ id: 17, email: 'test@example.test', full_name: 'Browser Test', role: 'CUSTOMER', status: 'ACTIVE', addresses: [], created_at: now }]
  if (path.includes('notifications')) return [{ items: [], total: 0, unread_count: 0 }]
  if (path.includes('conversations')) return [path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }]
  if (path === '/orders/88' && method === 'GET') return [state.order]
  if (path === '/orders/88/payments') return [state.payments]
  if (/^\/payments\/\d+\/refresh$/.test(path)) { errors.push('a MOCK payment must not be refreshed at the gateway'); return [{}] }
  return [{}]
}

try {
  browser = spawn(edge, ['--headless=new', '--no-sandbox', '--disable-extensions', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--remote-debugging-port=0', `--user-data-dir=${scratch}`, 'about:blank'], { windowsHide: true, stdio: 'ignore' })
  closeBrowserOnStop(browser)
  let debugPort
  for (let n = 0; n < 600; n++) { try { debugPort = Number((await readFile(join(scratch, 'DevToolsActivePort'), 'utf8')).split('\n')[0]); break } catch { await sleep(100) } }
  assert.ok(debugPort, 'Browser did not expose a debugging port')
  const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json()
  ws = new WebSocket(targets.find((v) => v.type === 'page').webSocketDebuggerUrl)
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject })
  let nextId = 0
  const pending = new Map()
  const command = (method, params = {}) => new Promise((resolve, reject) => { const id = ++nextId; const timer = setTimeout(() => { pending.delete(id); reject(new Error('CDP timeout: ' + method)) }, 15000); pending.set(id, { resolve: (value) => { clearTimeout(timer); resolve(value) }, reject: (error) => { clearTimeout(timer); reject(error) } }); ws.send(JSON.stringify({ id, method, params })) })
  const fulfill = (id, data, code = 200, mime = 'application/json') => command('Fetch.fulfillRequest', { requestId: id, responseCode: code, responseHeaders: [{ name: 'Content-Type', value: mime }, { name: 'Access-Control-Allow-Origin', value: '*' }, { name: 'Access-Control-Allow-Headers', value: '*' }, { name: 'Access-Control-Allow-Methods', value: 'GET,POST,PATCH,PUT,DELETE,OPTIONS' }], body: (Buffer.isBuffer(data) ? data : Buffer.from(typeof data === 'string' ? data : JSON.stringify(data))).toString('base64') })

  ws.onmessage = async (message) => {
    const msg = JSON.parse(message.data)
    if (msg.id) { const p = pending.get(msg.id); pending.delete(msg.id); if (p) msg.error ? p.reject(new Error(JSON.stringify(msg.error))) : p.resolve(msg.result); return }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text)
    if (msg.method !== 'Fetch.requestPaused') return
    const { requestId, request } = msg.params
    const u = new URL(request.url)
    if (u.hostname === '127.0.0.1') return void command('Fetch.continueRequest', { requestId })
    if (request.method === 'OPTIONS') return void fulfill(requestId, {})
    const path = u.pathname.replace('/api/v1', '')
    log.push(`${request.method} ${path}`)
    try {
      const [data, code = 200, mime = 'application/json'] = answer(request.method, u.hostname, path)
      await fulfill(requestId, data, code, mime)
    } catch (e) { errors.push(e.message); await fulfill(requestId, { error: { code: 'TEST_ERROR', message: e.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  await command('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.setItem('aivhrs-auth',JSON.stringify({access:'test-only',refresh:'test-only'}));localStorage.setItem('aivhrs-user',JSON.stringify({id:17,name:'Browser Test',role:'customer',apiRole:'CUSTOMER'}));if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');` })
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 120; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}\n${errors.join('\n')}\n${log.slice(-12).join('\n')}\n${await evaluate('document.body.innerText')}`) }
  /** A screenshot of the page, or of one element (`selector`) wherever it is on the page. */
  const shot = async (name, selector) => {
    const clip = selector ? await evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.left + scrollX, y: r.top + scrollY, width: r.width, height: r.height, scale: 1 } })()`) : undefined
    const r = await command('Page.captureScreenshot', { format: 'png', ...(clip ? { clip, captureBeyondViewport: true } : {}) })
    const f = join(shots, name); await writeFile(f, Buffer.from(r.data, 'base64')); console.log('Screenshot: ' + f)
  }
  const noOverflow = async (label) => assert.equal(await evaluate('document.documentElement.scrollWidth > innerWidth + 1'), false, `horizontal overflow: ${label}`)
  const text = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)})?.innerText ?? ''`)
  const restoreBtn = `document.querySelector('.co-restore-head button')`
  const upload = (name, mime) => evaluate(`(() => { const input = document.querySelector('.co-drop input[type=file]'); const dt = new DataTransfer(); dt.items.add(new File([new Uint8Array([1,2,3])], ${JSON.stringify(name)}, { type: ${JSON.stringify(mime)} })); input.files = dt.files; input.dispatchEvent(new Event('change', { bubbles: true })) })()`)
  // A saved draft with content opens on the materials step: go back to the first one.
  const firstStep = async () => { await wait(`!!document.querySelector('.co-step')`, 'steps'); await evaluate(`document.querySelector('.co-step').click()`); await sleep(150) }
  const setLang = async (lang) => { await evaluate(`localStorage.setItem('aivhrs-lang', ${JSON.stringify(lang)})`) }

  await command('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false })
  /** Opens the result page for an order in `status` with these payments and waits until it has a verdict. */
  const result = async (status, payments, { cancelled = false, seconds = 12 } = {}) => {
    state.order = order(status); state.payments = payments
    await command('Page.navigate', { url: `http://127.0.0.1:${port}/payment/result?order_id=88${cancelled ? '&cancelled=1' : ''}` })
    const settled = `(() => { const h = document.querySelector('.vh-panel h1, .vh-panel h2'); return !!h && !/Checking your payment/.test(h.textContent) })()`
    for (let i = 0; i < seconds * 10; i++) { if (await evaluate(settled)) break; await sleep(100) }
    return (await text('.vh-panel')).replace(/\s+/g, ' ')
  }
  const links = () => evaluate(`[...document.querySelectorAll('.vh-panel a')].map(a => a.textContent.trim() + ' -> ' + a.getAttribute('href')).join(' | ')`)
  const NOT_TAKEN = 'No money was taken'
  const FAILED = 'The payment did not go through.'

  // 1. Cancelled order, and the customer's money arrived on its closed link. Before: "Payment received. Order ... is paid."
  let seen = await result('CANCELLED', [pay('DEPOSIT', 'CANCELLED', { refund: 'DUE' })])
  assert.ok(seen.includes('Your money arrived, but it is not on the order.'), seen)
  assert.ok(seen.includes('arrived when order VH-PR-1 was no longer waiting for a payment') && seen.includes('The workshop will send this money back to you'), seen)
  assert.ok(!seen.includes('Payment received') && !seen.includes('is paid') && !seen.includes(NOT_TAKEN), 'neither "paid" nor "nothing taken"')
  assert.equal(await links(), 'View order -> /orders/88/review', 'nothing to pay again on a cancelled order')
  await noOverflow('refund on a cancelled order'); await shot('result-1-cancelled-refund.png')

  // 2. Cancelled order, nothing received (the customer left the gateway): not "paid" either.
  seen = await result('CANCELLED', [pay('DEPOSIT', 'CANCELLED')], { cancelled: true })
  assert.ok(seen.includes('This order is no longer waiting for a payment.') && seen.includes('nothing has been recorded this time'), seen)
  assert.ok(!seen.includes('Payment received') && !seen.includes('is paid'), seen)

  // 3. The order still waits, a newer transaction is open, and the money went to the old, closed one. Before: the page waited
  // and then said "the order updates by itself". It never does: the money is not on the order.
  seen = await result('AWAITING_DEPOSIT', [pay('DEPOSIT', 'CANCELLED', { refund: 'DUE' }), pay('DEPOSIT', 'PENDING', { at: 60 })])
  assert.ok(seen.includes('Your money arrived, but it is not on the order.') && seen.includes('order VH-PR-1 is still unpaid'), seen)
  assert.ok(seen.includes('pay again with a new transaction') && !seen.includes('updates by itself') && !seen.includes(NOT_TAKEN), seen)
  assert.equal(await links(), 'Pay again -> /orders/88/deposit | View order -> /orders/88/review')
  await shot('result-3-old-link.png')
  // ... and once the workshop has opened the refund, the page says so
  seen = await result('AWAITING_DEPOSIT', [pay('DEPOSIT', 'CANCELLED', { refund: 'IN_PROGRESS' }), pay('DEPOSIT', 'PENDING', { at: 60 })])
  assert.ok(seen.includes('The workshop has opened a refund for this money.'), seen)

  // 4. The customer changed how to receive the order: the open transaction was closed and nothing was paid. Before: "Payment
  // failed. No money was taken this time." It is not a failed payment; the page waits a little for a late report first.
  seen = await result('AWAITING_FINAL_PAYMENT', [pay('FINAL', 'CANCELLED'), pay('SHIPPING', 'CANCELLED')], { seconds: 22 })
  assert.ok(seen.includes('No payment has been recorded.') && seen.includes('when you changed how to receive the order'), seen)
  assert.ok(!seen.includes(FAILED) && !seen.includes(NOT_TAKEN), seen)
  assert.equal(await links(), 'Pay -> /orders/88/payment')
  await shot('result-4-nothing-paid.png')
  // an old deposit that was cancelled long ago says nothing about the final payment
  seen = await result('AWAITING_FINAL_PAYMENT', [pay('DEPOSIT', 'SUCCESS'), pay('FINAL', 'CANCELLED', { at: 60 })], { cancelled: true })
  assert.ok(seen.includes('The payment was cancelled.'), seen)

  // 5. A payment the gateway reported as failed is still a failed payment.
  seen = await result('AWAITING_DEPOSIT', [pay('DEPOSIT', 'FAILED')])
  assert.ok(seen.includes(FAILED) && seen.includes(NOT_TAKEN), seen)
  assert.equal(await links(), 'Try again -> /orders/88/deposit')

  // 6. Paid: unchanged. With money on another, closed transaction as well, that is said under the result.
  seen = await result('CONFIRMED', [pay('DEPOSIT', 'SUCCESS')])
  assert.ok(seen.includes('Deposit received') && !seen.includes('no longer counts'), seen)
  seen = await result('CONFIRMED', [pay('DEPOSIT', 'CANCELLED', { refund: 'DUE' }), pay('DEPOSIT', 'SUCCESS', { at: 60 })])
  assert.ok(seen.includes('Deposit received') && seen.includes('some money went to a transaction that no longer counts') && seen.includes('send it back to you'), seen)
  await shot('result-6-paid-and-extra.png')
  seen = await result('READY_TO_DELIVER', [pay('DEPOSIT', 'SUCCESS'), pay('FINAL', 'SUCCESS', { at: 60 })])
  assert.ok(seen.includes('Payment received.') && seen.includes('Order VH-PR-1 is paid'), seen)

  // 7. Money that was already sent back is not announced again.
  seen = await result('CANCELLED', [pay('DEPOSIT', 'CANCELLED', { refund: 'DONE' })], { cancelled: true })
  assert.ok(seen.includes('This order is no longer waiting for a payment.') && !seen.includes('Your money arrived'), seen)

  // 8. Vietnamese and Japanese at phone width: no raw keys, no sideways scroll.
  for (const lang of ['vi', 'ja']) {
    await setLang(lang)
    await command('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
    await result('AWAITING_DEPOSIT', [pay('DEPOSIT', 'CANCELLED', { refund: 'DUE' }), pay('DEPOSIT', 'PENDING', { at: 60 })])
    const body = await text('.vh-panel')
    assert.equal(/\b(pr|dp)\.[a-zA-Z0-9.]+\b/.test(body), false, `raw key shown in ${lang}: ${body}`)
    assert.ok(body.includes('VH-PR-1'))
    await noOverflow(`refund, ${lang} 390`); await shot(`result-8-${lang}-390.png`)
  }

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: payment result page (money on a closed transaction is said so and never read as paid or as nothing taken, on a cancelled order and on one that still waits; a closed transaction with nothing paid is not a failed payment; a failed one still is; paid, paid with extra money to return, money already returned; vi/ja at 390). All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
