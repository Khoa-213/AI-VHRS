// Real Edge DOM test of Account > Order tracking (/account/tracking, owner 2026-12-08), every API call intercepted (no
// backend, no carrier). Covers: the menu item and its count under Order history, the list of orders not yet with the
// customer, the chosen order's steps, next step, journey (order moves and carrier reports) and waybill card, choosing
// another order (?o=), an order waiting for the customer, pick-up at the workshop, a failed delivery with the carrier's
// reason, no order, a server error, en / vi / ja, dark and light, phone width. Run `npm run build` first.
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
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-tracking-browser-'))
const shots = process.env.TRACKING_SHOTS || scratch
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-12-08T03:00:00Z'

const at = (h) => new Date(Date.parse(now) + h * 3600000).toISOString()
const ADDRESS = { receiver: 'Nguyễn An', phone: '0900000001', street: '12 Lê Lợi', ward_name: 'Phường Bến Nghé', province_name: 'TP. Hồ Chí Minh' }
const order = (id, status, extra = {}) => ({
  id, code: `VHRS-T${id}`, order_type: 'OT3_TEMPLATE', order_status: status, production_status: 'NOT_STARTED',
  paper_type_id: 1, pen_type_id: 1, ink_color_id: 1, workshop_suggest_materials: false, quantity: 2, char_count: 40,
  estimated_price_min: null, estimated_price_max: null, customer_note: null, info_request_note: null, reject_reason: null, reject_note: null,
  total_amount: '139400', deposit_amount: '69700', deposit_pct: '50', eta: null, last_saved_at: at(-48), submitted_at: at(-48), created_at: at(-50),
  inputs: [], warnings: [], delivery_method: null, delivery_address: null, pickup_slot_start: null, pickup_slot_end: null,
  shipping_carrier: null, shipping_service_code: null, shipping_eta: null, completed_at: null, received_confirmed_at: null, ...extra,
})
const ev = (h, kind, status, extra = {}) => ({ at: at(h), kind, status, waybill_code: null, carrier: null, reason: null, ...extra })
const ORDERS = {
  201: order(201, 'DELIVERING', { delivery_method: 'DELIVERY', delivery_address: ADDRESS, shipping_carrier: 'GHN', shipping_eta: at(50) }),
  202: order(202, 'QUOTED'),
  203: order(203, 'READY_TO_DELIVER', { delivery_method: 'PICKUP', delivery_address: { receiver: 'Nguyễn An', phone: '0900000001' }, pickup_slot_start: at(30), pickup_slot_end: at(31) }),
  204: order(204, 'DELIVERING', { delivery_method: 'DELIVERY', delivery_address: ADDRESS, shipping_carrier: 'GHN', shipping_eta: at(20) }),
}
const TRACKS = {
  201: [ev(-2, 'SHIPMENT', 'PICKED_UP', { waybill_code: 'L8KXQ3RV', carrier: 'GHN' }), ev(-2, 'ORDER', 'DELIVERING'), ev(-5, 'SHIPMENT', 'CREATED', { waybill_code: 'L8KXQ3RV', carrier: 'GHN' }),
    ev(-6, 'ORDER', 'READY_TO_DELIVER'), ev(-10, 'ORDER', 'AWAITING_FINAL_PAYMENT'), ev(-12, 'ORDER', 'AWAITING_ACCEPTANCE'), ev(-20, 'ORDER', 'CONFIRMED'),
    ev(-30, 'ORDER', 'AWAITING_DEPOSIT'), ev(-31, 'ORDER', 'QUOTED'), ev(-40, 'ORDER', 'ACCEPTED'), ev(-48, 'ORDER', 'SUBMITTED')],
  202: [ev(-1, 'ORDER', 'QUOTED'), ev(-3, 'ORDER', 'ACCEPTED'), ev(-48, 'ORDER', 'SUBMITTED')],
  203: [ev(-1, 'ORDER', 'READY_TO_DELIVER'), ev(-5, 'ORDER', 'AWAITING_FINAL_PAYMENT'), ev(-48, 'ORDER', 'SUBMITTED')],
  204: [ev(-1, 'SHIPMENT', 'FAILED', { waybill_code: 'L8KW07TZ', carrier: 'GHN', reason: 'Khách không nghe máy' }), ev(-4, 'SHIPMENT', 'PICKED_UP', { waybill_code: 'L8KW07TZ', carrier: 'GHN' }),
    ev(-4, 'ORDER', 'DELIVERING'), ev(-48, 'ORDER', 'SUBMITTED')],
}
const ship = (id, code, status, h) => ({ id, order_id: 0, carrier: 'GHN', service_code: '2', waybill_code: code, status, fee: '22000', eta: at(h), picked_up_at: at(-2), delivered_at: null, mode: 'SANDBOX', tracking_url: `https://donhang.ghn.vn/?order_code=${code}`, created_at: at(-5) })
const SHIPS = { 201: [ship(1, 'L8KXQ3RV', 'PICKED_UP', 50)], 204: [ship(2, 'L8KW07TZ', 'FAILED', 20)] }
const state = { list: [201, 202, 203], listFails: false }
const log = []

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
function answer(method, host, path, query) {
  if (path === '/me') return [{ id: 17, email: 'test@example.test', full_name: 'Browser Test', role: 'CUSTOMER', status: 'ACTIVE', addresses: [], created_at: now }]
  if (path.includes('notifications')) return [{ items: [], total: 0, unread_count: 0 }]
  if (path.includes('conversations')) return [path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }]
  if (path === '/orders' && method === 'GET') {
    const asked = query.getAll('status')
    const tracked = asked.includes('DELIVERING') && asked.includes('QUOTED') && !asked.includes('COMPLETED')
    const size = Number(query.get('page_size'))
    if (tracked && state.listFails && size > 1) return [{ error: { code: 'INTERNAL', message: 'boom' } }, 500]
    const items = tracked ? state.list.map((id) => ORDERS[id]) : []
    return [{ items: size === 1 ? items.slice(0, 1) : items, total: tracked ? items.length : asked.includes('DRAFT') ? 2 : 9, page: 1, page_size: size }]
  }
  const tr = /^\/orders\/(\d+)\/tracking$/.exec(path)
  if (tr) return [{ order_id: Number(tr[1]), order_status: ORDERS[tr[1]].order_status, events: TRACKS[tr[1]] }]
  const sh = /^\/orders\/(\d+)\/shipment$/.exec(path)
  if (sh) return [SHIPS[sh[1]] ?? []]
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
      const [data, code = 200, mime = 'application/json'] = answer(request.method, u.hostname, path, u.searchParams)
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
  const prefs = (lang, theme) => evaluate(`localStorage.setItem('aivhrs-lang', ${JSON.stringify(lang)}); localStorage.setItem('aivhrs-theme', ${JSON.stringify(theme)})`)
  const open = async (q = '') => {
    await command('Page.navigate', { url: `http://127.0.0.1:${port}/account/tracking${q}` })
    await wait(`!!document.querySelector('.tk-detail .tk-ev, .ac-empty, .ac-body .lg-error')`, 'tracking page')
  }
  const clean = (s) => s.replace(/\s+/g, ' ')
  const noKeys = (body, lang) => assert.equal(/\b(tk|os|sp|ot|acct)\.[a-zA-Z0-9_.]+\b/.test(body), false, `raw key shown in ${lang}: ${body}`)

  await command('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false })
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/` }); await wait(`document.readyState === 'complete'`, 'first page')
  await prefs('en', 'dark')
  // 1. The menu item sits right under Order history, with the count of orders not yet with the customer.
  await open()
  const nav = await evaluate(`[...document.querySelectorAll('.ac-nav .ac-nav-item')].map(a => a.innerText.replace(/\\s+/g, ' ').trim())`)
  const i = nav.findIndex((x) => x.startsWith('Order history'))
  assert.equal(nav[i + 1], 'Order tracking 3', nav.join(' | '))
  assert.equal(await evaluate(`document.querySelector('.ac-nav-item.on')?.getAttribute('href')`), '/account/tracking')
  // 2. The first order opens: delivering with GHN, five steps, the journey newest first, the waybill.
  assert.equal(await evaluate(`document.querySelectorAll('.tk-card').length`), 3)
  let detail = clean(await text('.tk-detail'))
  assert.ok(detail.includes('VHRS-T201') && detail.includes('Delivering'), detail)
  assert.ok(detail.includes("This is the carrier's estimate, not an appointment."), detail)
  assert.equal(await evaluate(`document.querySelectorAll('.tk-steps li').length`), 5)
  assert.equal(await evaluate(`document.querySelectorAll('.tk-steps li.past').length`), 4)
  assert.equal(await evaluate(`[...document.querySelectorAll('.tk-step-day')].filter(x => x.textContent.trim()).length`), 5, 'each reached step has its day')
  const journey = await evaluate(`[...document.querySelectorAll('.tk-ev-title')].map(x => x.textContent)`)
  assert.equal(journey[0], 'Collected by carrier', 'newest event first')
  assert.equal(journey.length, TRACKS[201].length)
  assert.equal(await evaluate(`document.querySelectorAll('.tk-ev .tk-tag').length`), 2, 'carrier tag on carrier events only')
  assert.ok(detail.includes('L8KXQ3RV') && detail.includes('12 Lê Lợi'), detail)
  assert.equal(await evaluate(`document.querySelector('.tk-side a[target=_blank]')?.getAttribute('href')`), 'https://donhang.ghn.vn/?order_code=L8KXQ3RV')
  assert.equal(await evaluate(`document.querySelector('.tk-actions a')?.getAttribute('href')`), '/orders/201/review')
  await noOverflow('en dark 1280'); await shot('tracking-1-en-dark.png')

  // 3. Another order is chosen with ?o=: one waiting for the customer has "Take action".
  await evaluate(`document.querySelectorAll('.tk-card')[1].click()`)
  await wait(`location.search === '?o=202' && document.querySelector('.tk-detail')?.innerText.includes('VHRS-T202')`, 'second order')
  await wait(`document.querySelectorAll('.tk-ev').length === 3`, 'second journey')
  detail = clean(await text('.tk-detail'))
  assert.ok(detail.includes('The quote is ready.'), detail)
  assert.equal(await evaluate(`document.querySelector('.tk-next a')?.getAttribute('href')`), '/orders/202/review')
  assert.equal(await evaluate(`document.querySelector('.tk-card.on')?.getAttribute('aria-current')`), 'true')

  // 4. Pick-up at the workshop: the slot and the workshop's address, no waybill.
  await open('?o=203')
  detail = clean(await text('.tk-detail'))
  assert.ok(detail.includes('Pick-up at the workshop') && detail.includes('Give the order code VHRS-T203 to the staff.'), detail)
  assert.equal(await evaluate(`document.querySelector('.tk-side a[target=_blank]')`), null)

  // 5. A failed delivery: red title, the carrier's reason, a way to reach the workshop.
  state.list = [204, 201]
  await open()
  await wait(`!!document.querySelector('.tk-next--bad')`, 'failed delivery')
  detail = clean(await text('.tk-detail'))
  assert.equal(await text('.tk-head h3'), 'Delivery failed')
  assert.ok(detail.includes('Khách không nghe máy'), detail)
  assert.equal(await evaluate(`document.querySelectorAll('.tk-next button').length`), 1)
  assert.equal(await evaluate(`document.querySelectorAll('.tk-steps li.now.bad').length`), 1)
  await shot('tracking-5-failed.png')

  // 6. vi light and ja dark, desktop and phone: every word translated, nothing scrolls sideways.
  state.list = [201, 202, 203, 204]
  for (const [lang, theme] of [['vi', 'light'], ['ja', 'dark']]) {
    await prefs(lang, theme)
    for (const [w, h] of [[1280, 900], [390, 844]]) {
      await command('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 })
      await open('?o=204')
      await wait(`!!document.querySelector('.tk-next--bad')`, `failed ${lang}`)
      const body = await text('.ac-body')
      noKeys(body, lang)
      assert.ok(body.includes('VHRS-T204') && body.includes('Khách không nghe máy'))
      assert.equal(await evaluate(`document.documentElement.getAttribute('data-theme')`), theme)
      await noOverflow(`${lang} ${w}`); await shot(`tracking-6-${lang}-${theme}-${w}.png`)
    }
  }
  const jaNav = await evaluate(`[...document.querySelectorAll('.ac-nav .ac-nav-item')].map(a => a.innerText).join('|')`)
  assert.ok(jaNav.includes('注文の追跡'), jaNav)

  // 7. Nothing on its way, then a server error.
  await prefs('en', 'light')
  await command('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false })
  state.list = []
  await open()
  assert.ok((await text('.ac-empty')).includes('Nothing on its way'))
  assert.equal(await evaluate(`document.querySelector('.ac-empty a')?.getAttribute('href')`), '/account/orders')
  state.list = [201]; state.listFails = true
  await open()
  assert.ok((await text('.ac-body .lg-error')).length > 0)

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: order tracking (menu item and count under Order history, list, steps with days, journey newest first with carrier tags, waybill and carrier link, ?o= choice, action order, pick-up, failed delivery with the carrier reason, vi/ja dark/light at 1280 and 390, empty, server error). All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
