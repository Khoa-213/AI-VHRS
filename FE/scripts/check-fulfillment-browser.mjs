// Real Edge DOM smoke test, with all API/storage calls intercepted. No production credentials or data.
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
assert.ok(existsSync(join(root, 'dist/index.html')), 'Run npm.cmd run build first')
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-fulfillment-browser-'))
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-10-25T00:00:00Z'
let actorRole = 'STAFF', mutations = 0, nextId = 100, shipmentError = false, closeBlocked = false
const closed = []          // what the Manager's close sent
const followup = { waited: 0, mark: null, calls: [], sms: false }      // the order's wait for collection, as the Manager's panel reads it; sms: the Admin's text-SMS switch (off by default)
const order = { id: 42, code: 'VH-TEST-SHIPPING', customer_name: 'Test Customer', assigned_staff_id: 17, order_type: 'OT3_TEMPLATE', order_status: 'READY_TO_DELIVER', production_status: 'FINISHED', total_amount: '7400', deposit_amount: '3700', deposit_pct: '50', delivery_method: 'DELIVERY', delivery_address: { receiver: 'Test Recipient', phone: '0901234567', street: 'Test street', ward_name: 'Test ward', district_name: 'Test district', province_name: 'Test city' }, shipping_carrier: 'GHTK', shipping_service_code: 'STANDARD', quantity: 1, inputs: [], created_at: now, submitted_at: now, pickup_slot_start: now, pickup_slot_end: now, completed_at: null, received_confirmed_at: null }
const payments = ['DEPOSIT','FINAL','SHIPPING'].map((type, i) => ({ id: i + 1, type, amount: i === 2 ? '30000' : '3700', status: 'SUCCESS', gateway: 'VNPAY', mode: 'MOCK', created_at: now }))
// ... and money on a closed transaction that is still owed to the customer (not counted in the sums of the paid rows)
payments.push({ id: 9, type: 'FINAL', amount: '3700', status: 'CANCELLED', gateway: 'PAYOS', mode: 'MOCK', needs_refund: true, refund_state: 'DUE', created_at: now })
const shipments = []
const moves = { CREATED:['PICKED_UP','DELIVERING','DELIVERED','FAILED','RETURNED','CANCELLED'], PICKED_UP:['DELIVERING','DELIVERED','FAILED','RETURNED'], DELIVERING:['DELIVERED','FAILED','RETURNED'], FAILED:['DELIVERING','DELIVERED','RETURNED'], DELIVERED:[], RETURNED:[], CANCELLED:[] }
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
  const fulfill = (id, data, code = 200, mime = 'application/json') => command('Fetch.fulfillRequest', { requestId: id, responseCode: code, responseHeaders: [{ name: 'Content-Type', value: mime }, { name: 'Access-Control-Allow-Origin', value: '*' }, { name: 'Access-Control-Allow-Headers', value: '*' }, { name: 'Access-Control-Allow-Methods', value: 'GET,POST,PATCH,PUT,DELETE,OPTIONS' }], body: (Buffer.isBuffer(data) ? data : Buffer.from(JSON.stringify(data))).toString('base64') })


  ws.onmessage = async (message) => {
    const msg = JSON.parse(message.data)
    if (msg.id) { const p = pending.get(msg.id); pending.delete(msg.id); if (p) msg.error ? p.reject(new Error(JSON.stringify(msg.error))) : p.resolve(msg.result); return }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.text)
    if (msg.method !== 'Fetch.requestPaused') return
    const { requestId, request } = msg.params
    const u = new URL(request.url)
    if (u.hostname === '127.0.0.1') return void command('Fetch.continueRequest', { requestId })
    if (request.method === 'OPTIONS') return void fulfill(requestId, {})
    const path = u.pathname.replace('/api/v1', '')
    const body = JSON.parse(request.postData || '{}')
    let data = {}
    try {
      if (request.method !== 'GET') {
        mutations++
        assert.ok(actorRole === 'STAFF' || path === '/orders/42/receipt' || (actorRole === 'MANAGER' && ['/manager/orders/42/close', '/manager/orders/42/pickup-contact'].includes(path)), 'Read-only role attempted a mutation')
      }
      if (path === '/me') data = { id: 17, email: 'test@example.test', full_name: 'Browser Test', role: actorRole, status: 'ACTIVE', addresses: [], created_at: now }
      else if (path === '/workshop/orders/42' || path === '/orders/42') data = order
      else if (path === '/workshop/orders') { const statuses = u.searchParams.getAll('status'); const visible = !statuses.length || statuses.includes(order.order_status); data = { items: visible ? [order] : [], total: visible ? 1 : 0, page: 1, page_size: 50 } }
      else if (path.endsWith('/payments')) data = payments
      else if (path.endsWith('/quotations') || path.endsWith('/jobs') || path.startsWith('/catalog/')) data = []
      else if (path === '/manager/staff') data = [{ id:17, full_name:'Staff One', open_orders:1 }, { id:18, full_name:'Staff Two', open_orders:0 }]
      // D08: closing a stuck order (Manager) and turning a failed delivery into a collection (Staff); D04: cancelling an ACCEPTED order
      else if (path === '/manager/orders/42/close-preview') data = closeBlocked
        ? { order_id: 42, order_status: order.order_status, allowed: false, error_code: 'SHIPMENT_IN_TRANSIT', message: 'Hàng đang trên đường giao.', refundable: '37400' }
        : { order_id: 42, order_status: order.order_status, allowed: true, error_code: null, message: null, refundable: '37400' }
      // An order nobody comes to collect: what the Manager sees, and the record of calling the customer (2026-11-30)
      else if (path === '/manager/orders/42/pickup-followup') data = { order_id: 42, applies: order.order_status === 'READY_TO_DELIVER' && order.delivery_method === 'PICKUP', waiting_since: now, waited_days: followup.waited, overdue_days: 7, overdue: followup.waited >= 7, contacted_days: 7, unreachable_days: 3, mark: followup.mark, sms_enabled: followup.sms }
      else if (path === '/manager/orders/42/pickup-contact') {
        assert.ok(['CONTACTED', 'UNREACHABLE'].includes(body.result) && body.note.trim().length >= 5 && followup.waited >= 7)
        followup.calls.push(body)
        const days = body.result === 'CONTACTED' ? 7 : 3
        followup.mark = { result: body.result, note: body.note, marked_at: now, marked_by_name: 'Browser Test', cancel_after_days: days, cancel_at: new Date(Date.parse(now) + days * 86400000).toISOString() }
        data = { order_id: 42, applies: true, waiting_since: now, waited_days: followup.waited, overdue_days: 7, overdue: true, contacted_days: 7, unreachable_days: 3, mark: followup.mark, sms_enabled: followup.sms, sms: followup.sms ? 'UNAVAILABLE' : 'OFF' }
      }
      else if (path === '/manager/orders/42/close') {
        assert.ok(body.reason.trim().length >= 10 && Number.isInteger(body.refund_amount) && body.refund_amount >= 0 && body.refund_amount <= 37400)
        closed.push(body); order.order_status = 'CANCELLED'
        data = { order_id: 42, order_status: 'CANCELLED', refundable_before: '37400', refund_id: body.refund_amount ? 9 : null, refund_amount: String(body.refund_amount) }
      }
      else if (path === '/workshop/orders/42/shipment/to-pickup') {
        assert.equal(order.order_status, 'DELIVERING'); assert.ok(['FAILED', 'RETURNED'].includes(shipments[0].status)); assert.ok(body.reason.trim().length >= 5)
        order.order_status = 'READY_TO_DELIVER'; order.delivery_method = 'PICKUP'; data = order
      }
      else if (path === '/workshop/orders/42/cancel') {
        assert.equal(order.order_status, 'ACCEPTED'); assert.ok(body.reason.trim().length >= 5)
        order.order_status = 'CANCELLED'; data = order
      }
      else if (path.startsWith('/manager/')) data = { items: [], total: 0 }
      else if (path === '/workshop/orders/42/shipment' && request.method === 'POST') {
        assert.equal(order.order_status === 'READY_TO_DELIVER' || order.order_status === 'DELIVERING', true)
        assert.ok(!shipments[0] || !['CREATED','PICKED_UP','DELIVERING'].includes(shipments[0].status))
        assert.ok(body.note === null || body.note.length <= 300)
        const row = { id:nextId++, order_id:42, carrier:order.shipping_carrier, service_code:order.shipping_service_code, waybill_code:'MOCK-GHTK-' + nextId, status:'CREATED', fee:'30000', eta:now, picked_up_at:null, delivered_at:null, mode:'MOCK', tracking_url:null, created_at:now, package_type:'FLAT', weight_g:120, is_fallback_fee:true, to_address:order.delivery_address, label_link:'https://storage.test/label.pdf', carrier_status_raw:null, created_by:17 }
        shipments.unshift(row); data = row
      } else if (path.endsWith('/shipment')) {
        if (shipmentError) return void fulfill(requestId, { error:{ code:'CARRIER_UNAVAILABLE', message:'Unavailable' } }, 502)
        data = shipments
      } else if (path.endsWith('/cancel')) {
        const row = shipments.find(s => s.id === Number(path.split('/')[3])); assert.equal(row.status,'CREATED'); assert.ok(body.reason.trim()); row.status='CANCELLED'; data=row
      } else if (path.endsWith('/mock-event')) {
        const row=shipments.find(s=>s.id===Number(path.split('/')[3])); assert.ok(moves[row.status].includes(body.status)); row.status=body.status
        if (['PICKED_UP','DELIVERING'].includes(body.status)) { order.order_status='DELIVERING'; row.picked_up_at=now }
        if (body.status==='DELIVERED') { order.order_status='COMPLETED'; order.completed_at=now; row.delivered_at=now }
        data={ result:'PROCESSED',status:row.status,order_status:order.order_status }
      } else if (path.endsWith('/pickup/confirm')) {
        assert.equal(order.order_status,'READY_TO_DELIVER'); assert.equal(order.delivery_method,'PICKUP')
        if(body.phone !== order.delivery_address.phone) return void fulfill(requestId,{error:{code:'PICKUP_PHONE_MISMATCH',message:'Wrong phone'}},422)
        order.order_status='COMPLETED'; order.completed_at=now; data=order
      } else if(path === '/orders/42/receipt') { assert.ok(['DELIVERING','COMPLETED'].includes(order.order_status)); order.received_confirmed_at=now; data=order }
      else if (path.endsWith('/product-photos')) data={photos:[],order_status:order.order_status}
      else if (path.includes('conversations')) data=path.endsWith('unread-count') ? {unread_count:0} : {items:[],total:0}
      else return void fulfill(requestId, { error:{code:'NOT_FOUND',message:'Fixture not found'} }, 404)
      await fulfill(requestId,data)
    } catch(e) { errors.push(e.message); await fulfill(requestId,{error:{code:'TEST_ERROR',message:e.message}},500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns:[{urlPattern:'*'}] })
  await command('Page.addScriptToEvaluateOnNewDocument',{source:`if(!localStorage.getItem('aivhrs-auth')){localStorage.setItem('aivhrs-auth',JSON.stringify({access:'test-only',refresh:'test-only'}));localStorage.setItem('aivhrs-user',JSON.stringify({id:17,name:'Browser Test',role:'staff',apiRole:'STAFF'}));}if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');`})
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 120; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}`) }
  const button = (text) => `[...document.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(text)})`
  const click = async (text) => {
    await wait(`!!(${button(text)}) && !(${button(text)}).disabled && !(${button(text)}).closest('fieldset:disabled')`, text)
    await evaluate(`(()=>{const el=(${button(text)});const parents=[];for(let p=el.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS'&&!p.open)parents.push(p);parents.reverse().forEach(p=>p.querySelector(':scope > summary').click());})()`)
    await evaluate(`(${button(text)}).click()`); await sleep(100)
  }


  const field = (selector,value) => evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});const p=e.tagName==='SELECT'?HTMLSelectElement.prototype:e.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(p,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}));})()`)
  const check = (text) => evaluate(`(()=>{const label=[...document.querySelectorAll('label')].find(l=>l.textContent.includes(${JSON.stringify(text)}));label.querySelector('input[type=checkbox]').click();})()`)
  const goto = (path='/staff/fulfillment/42') => command('Page.navigate',{url:`http://127.0.0.1:${port}${path}`})
  const role = async (value) => { actorRole=value; await evaluate(`localStorage.setItem('aivhrs-user',JSON.stringify({id:17,name:'Browser Test',role:${JSON.stringify(value==='CUSTOMER'?'customer':'staff')},apiRole:${JSON.stringify(value)}}))`) }
  await command('Emulation.setDeviceMetricsOverride',{width:1365,height:1000,deviceScaleFactor:1,mobile:false})
  await goto()
  await wait(`!!(${button('Create waybill')})`,'shipping panel')
  assert.equal(mutations,0)
  assert.equal(await evaluate(`document.querySelector('.fulfillment').open`),true)
  // Money that reached the workshop on a closed transaction and has no refund opened yet (refund_state DUE): the Staff is told
  // in the workshop's words and sent to the refunds desk. Before, this panel showed the customer's sentence.
  const owed = await evaluate(`document.querySelector('.fulfillment .sp-payment .wk-warn')?.innerText ?? ''`)
  assert.ok(owed.includes('has not been sent back to the customer yet') && owed.includes('Open the refunds desk'), owed)
  assert.equal(await evaluate(`document.querySelector('.fulfillment .sp-payment .wk-warn a').getAttribute('href')`), '/staff/refunds')
  await field('.fulfillment .sp-form textarea','Keep this packing note')
  await evaluate(`document.querySelector('.fulfillment > summary').click()`)
  assert.equal(await evaluate(`document.querySelector('.fulfillment').open`),false,'Fulfillment collapses')
  await evaluate(`document.querySelector('.fulfillment > summary').click()`)
  assert.equal(await evaluate(`document.querySelector('.fulfillment .sp-form textarea').value`),'Keep this packing note','Collapse keeps unsent form input')

  assert.ok(await evaluate(`(${button('Create waybill')}).disabled`))
  await check('I checked the recipient, address and product')
  await click('Create waybill')
  await wait(`document.querySelector('.sp-shipment')!==null`,'waybill created')
  assert.equal(order.order_status,'READY_TO_DELIVER','Creating a waybill must not mark the order delivering')
  assert.equal(await evaluate(`document.querySelector('.sp-history').open`),false,'History starts collapsed')
  await evaluate(`document.querySelector('.sp-history > summary').click()`)
  assert.equal(await evaluate(`document.querySelector('.sp-history').open`),true)
  await evaluate(`document.querySelector('.sp-history > summary').click()`)
  assert.equal(await evaluate(`document.querySelector('.sp-history').open`),false)
  for(const lang of ['vi','ja']) {
    await evaluate(`localStorage.setItem('aivhrs-lang',${JSON.stringify(lang)})`)
    await command('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true})
    await goto(); await wait(`!!document.querySelector('.sp-demo')`,'translated mock form')
    assert.ok(await evaluate(`(()=>{const f=document.querySelector('.sp-demo').getBoundingClientRect();const l=document.querySelector('.sp-demo legend').getBoundingClientRect();return f.width>0&&f.height>0&&l.top>=f.top&&l.left>=f.left&&l.right<=f.right+1})()`),'Legend stays inside the test card')
    assert.ok(await evaluate(`document.querySelector('.sp-demo .wk-warn').scrollWidth<=document.querySelector('.sp-demo .wk-warn').clientWidth+1`),'Warning copy wraps')
    assert.ok(await evaluate('document.documentElement.scrollWidth<=391'),'No mobile overflow')
    await evaluate(`document.querySelector('.sp-demo').scrollIntoView({block:'center',behavior:'instant'})`)
    await sleep(150)
    const shot=await command('Page.captureScreenshot',{format:'png',captureBeyondViewport:false})
    await writeFile(join(scratch,`mock-form-${lang}-mobile.png`),Buffer.from(shot.data,'base64'))
  }
  await evaluate(`localStorage.setItem('aivhrs-lang','en')`)
  await command('Emulation.setDeviceMetricsOverride',{width:1365,height:1000,deviceScaleFactor:1,mobile:false})
  await goto(); await wait(`!!document.querySelector('.sp-shipment')`,'restored shipment')

  await wait(`document.querySelector('.sp-shipment a[target="_blank"]')!==null`,'label')
  assert.equal(await evaluate(`document.querySelector('.sp-shipment a').getAttribute('href')`),'https://storage.test/label.pdf')
  await click('Cancel waybill')
  assert.ok(await evaluate(`(${button('Confirm waybill cancellation')}).disabled`))
  await field('.sp-shipment textarea','Test cancellation')
  await click('Confirm waybill cancellation')
  await wait(`!!(${button('Create replacement waybill')})`,'replacement enabled')
  assert.equal(order.order_status,'READY_TO_DELIVER')
  await check('I checked the recipient, address and product')
  await click('Create replacement waybill')
  await wait(`document.querySelectorAll('.sp-shipment').length===2`,'replacement history')
  await check('I understand this test event')
  await click('Send simulated carrier event')
  await wait(`document.querySelector('.sp-notice') && !document.querySelector('.sp-demo input:checked')`,'pickup processed')
  assert.equal(order.order_status,'DELIVERING')
  assert.equal(await evaluate(`!!(${button('Cancel waybill')})`),false)
  await field('.sp-demo select','FAILED'); await field('.sp-demo textarea','Recipient absent')
  await check('I understand this test event'); await click('Send simulated carrier event')
  await wait(`!!(${button('Create replacement waybill')})`,'failed delivery retry')
  assert.equal(order.order_status,'DELIVERING')
  assert.ok(await evaluate(`document.body.textContent.includes('The latest delivery failed')`))
  await field('.sp-demo select','RETURNED'); await field('.sp-demo textarea','Returned to workshop')
  await check('I understand this test event'); await click('Send simulated carrier event')
  await wait(`document.querySelector('.sp-shipment .chip').textContent==='Returned to workshop'`,'returned shipment')
  assert.equal(order.order_status,'DELIVERING')
  // D08: the parcel came back. The Staff in charge may turn the order into a collection at the workshop, with a reason.
  const inFieldset = (legend, value) => evaluate(`(()=>{const f=[...document.querySelectorAll('fieldset')].find(x=>x.querySelector('legend')?.textContent.includes(${JSON.stringify(legend)}));const e=f.querySelector('textarea');Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event('input',{bubbles:true}))})()`)
  assert.ok(await evaluate(`(${button('Switch to collection')}).disabled`), 'Switching to collection needs a reason')
  await inFieldset('Turn this delivery into a collection', 'no')
  assert.ok(await evaluate(`(${button('Switch to collection')}).disabled`), 'The reason needs at least 5 characters')
  await inFieldset('Turn this delivery into a collection', 'Customer will collect on Friday')
  await click('Switch to collection')
  await wait(`document.body.textContent.includes('The order now waits for collection at the workshop.')`, 'failed delivery became a collection')
  assert.equal(order.order_status, 'READY_TO_DELIVER'); assert.equal(order.delivery_method, 'PICKUP')
  assert.equal(await evaluate(`!!(${button('Switch to collection')})`), false, 'Nothing to switch once the order waits for collection')
  order.order_status = 'DELIVERING'; order.delivery_method = 'DELIVERY'                     // back to the returned parcel for the retry below
  await goto(); await wait(`!!(${button('Create replacement waybill')})`, 'returned parcel again')
  await check('I checked the recipient, address and product'); await click('Create replacement waybill')
  await wait(`document.querySelectorAll('.sp-shipment').length===3`,'third waybill')
  await field('.sp-demo select','DELIVERED'); await check('I understand this test event'); await click('Send simulated carrier event')
  await wait(`document.body.textContent.includes('The order has been handed over or delivered successfully.')`,'delivery completes order')
  assert.equal(order.order_status,'COMPLETED')
  const shippingImage = await command('Page.captureScreenshot',{format:'png',captureBeyondViewport:false})
  await writeFile(join(scratch,'shipping-desktop.png'),Buffer.from(shippingImage.data,'base64'))
  order.order_status='DELIVERING'; shipments[0].mode='SANDBOX'; shipments[0].status='PICKED_UP'; shipments[0].waybill_code='REAL-TEST-001'; shipments[0].tracking_url='https://tracking.test/001'
  await goto(); await wait(`document.body.textContent.includes('REAL-TEST-001')`,'real carrier shipment')
  assert.equal(await evaluate(`!!document.querySelector('.sp-demo')`),false,'Real shipments must not show mock controls')
  assert.equal(await evaluate(`!!(${button('Create replacement waybill')})`),false,'Active shipment must block replacement')
  order.order_status='AWAITING_FINAL_PAYMENT'; shipments.length=0
  await goto(); await wait(`document.querySelector('.fulfillment')!==null`,'unpaid shipment')
  assert.equal(await evaluate(`!!(${button('Create waybill')})`),false,'Unpaid order must not ship')
  order.order_status='READY_TO_DELIVER'; shipmentError=true
  await goto(); await wait(`document.querySelector('.fulfillment .lg-error')!==null`,'shipment fetch error')
  assert.equal(await evaluate(`!!(${button('Create waybill')})`),false,'A failed shipment read must not allow creating a duplicate')
  shipmentError=false
  order.order_status='READY_TO_DELIVER'; shipments.length=0
  await role('MANAGER'); const before=mutations; await goto()
  await wait(`document.querySelector('.fulfillment')!==null`,'manager read only')
  await wait(`document.body.textContent.includes('Only the Staff assigned')`,'read only help')
  assert.equal(await evaluate(`!!(${button('Create waybill')})`),false)
  assert.equal(await evaluate(`!!document.querySelector('.sp-demo')`),false)
  assert.equal(mutations,before)
  // D08: the one thing a Manager may do here is close an order that will not complete, with a reason and a refund amount.
  const exits = 'section[aria-label="Close an order that will not complete"]'
  closeBlocked = true
  await click('Close this order')
  await wait(`document.body.textContent.includes('The parcel is still on its way')`, 'the preview says why it cannot be closed')
  assert.equal(await evaluate(`!!(${button('Close the order')})`), false, 'No close button while the backend refuses')
  closeBlocked = false
  await goto(); await click('Close this order')
  await wait(`document.body.textContent.includes('Paid by the customer, not refunded yet')`, 'close preview')
  assert.ok(await evaluate(`(${button('Close the order')}).disabled`), 'Closing needs a reason')
  await field(`${exits} textarea`, 'Customer never collected after many reminders')
  await field(`${exits} input`, '99999')
  assert.ok(await evaluate(`(${button('Close the order')}).disabled`), 'The refund cannot exceed what is refundable')
  await field(`${exits} input`, '10000')
  await evaluate(`window.confirm=()=>false`); await click('Close the order'); await sleep(200)
  assert.equal(closed.length, 0, 'Declining the confirmation sends nothing')
  await evaluate(`window.confirm=()=>true`); await click('Close the order')
  await wait(`document.body.textContent.includes('Order closed. A refund request of')`, 'order closed by the Manager')
  assert.deepEqual(closed, [{ reason: 'Customer never collected after many reminders', refund_amount: 10000 }])
  assert.equal(order.order_status, 'CANCELLED')
  assert.equal(mutations, before + 1)
  // D04: the Staff in charge cancel an ACCEPTED order (nothing paid yet) with a reason; a Manager is not offered it.
  order.order_status = 'ACCEPTED'
  await goto(); await wait(`document.body.textContent.includes('VH-TEST-SHIPPING')`, 'accepted order for the Manager')
  assert.equal(await evaluate(`!!(${button('Cancel this order')})`), false, 'A Manager does not cancel an accepted order')
  await role('STAFF'); await goto(); await click('Cancel this order')
  const cancelBox = 'section[aria-label="Cancel an accepted order"]'
  assert.ok(await evaluate(`(${button('Cancel the order')}).disabled`), 'Cancelling needs a reason')
  await field(`${cancelBox} textarea`, 'Paper out of stock')
  await click('Cancel the order')
  await wait(`document.body.textContent.includes('Order cancelled. The customer has been notified.')`, 'accepted order cancelled')
  assert.equal(order.order_status, 'CANCELLED')
  order.order_status = 'READY_TO_DELIVER'; await role('MANAGER')
  // An order nobody comes to collect (owner's rule 2026-11-30). Within its week the Manager only sees how long it has waited;
  // once it is overdue the Manager records what came of calling the customer, and that starts the countdown to the cancellation.
  order.delivery_method = 'PICKUP'; followup.waited = 2; followup.mark = null; await goto()
  await wait(`document.body.textContent.includes('Waiting to be collected') && document.body.textContent.includes('The order is within its 7 days.')`, 'pickup follow-up, in time')
  assert.equal(await evaluate(`!!(${button('Record the outcome')})`), false, 'nothing to record while the order is in time')
  followup.waited = 9; await goto()
  await wait(`document.body.textContent.includes('The order is overdue for collection.') && !!(${button('Record the outcome')})`, 'pickup follow-up, overdue')
  assert.ok(await evaluate(`document.body.textContent.includes('9 days (overdue after 7 days)') && document.body.textContent.includes('you are reminded every day')`))
  assert.ok(await evaluate(`(${button('Record the outcome')}).disabled`), 'the outcome of the call has to be written down')
  const pfRadio = (label) => evaluate(`[...document.querySelectorAll('.wk-check')].find(l => l.textContent.includes(${JSON.stringify(label)})).querySelector('input[type=radio]').click()`)
  assert.ok(await evaluate(`document.body.textContent.includes('Reached: the order is cancelled after 7 days') && document.body.textContent.includes('Not reached: the order is cancelled after 3 days')`), 'both outcomes with their days')
  await pfRadio('Not reached')
  await field('fieldset.sp-form textarea', 'Called three times, no answer')
  await evaluate(`window.confirm=()=>false`); await click('Record the outcome'); await sleep(200)
  assert.equal(followup.calls.length, 0, 'nothing is recorded when the confirmation is declined')
  await evaluate(`window.asked=[];window.confirm=(q)=>{window.asked.push(q);return true}`); await click('Record the outcome')
  await wait(`document.body.textContent.includes('The customer could not be reached.') && document.body.textContent.includes('Record the outcome again')`, 'not reached recorded')
  assert.deepEqual(followup.calls, [{ result: 'UNREACHABLE', note: 'Called three times, no answer' }])
  // Text SMS is off until the Admin switches it on (2026-11-30): nothing was tried, so the panel and the question say nothing of SMS.
  const pfPanel = `([...document.querySelectorAll('section.wk-block')].find(s => s.textContent.includes('Waiting to be collected'))?.textContent ?? '')`
  assert.ok(await evaluate(`${pfPanel}.includes('nothing is refunded') && ${pfPanel}.includes('in the app and by e-mail') && !${pfPanel}.includes('SMS')`), 'no word of SMS while text SMS is off')
  assert.ok(await evaluate(`window.asked.length===1 && window.asked[0].includes('in the app and by e-mail') && !window.asked[0].includes('SMS')`), 'the question does not promise an SMS')
  // The Admin switched text SMS on, but this server cannot send free text: the Manager is told what became of it.
  followup.sms = true; await goto()
  await wait(`${pfPanel}.includes('in the app, by e-mail and by SMS')`, 'SMS named once it is switched on')
  await pfRadio('Not reached')
  await field('fieldset.sp-form textarea', 'Called again, still no answer')
  await evaluate(`window.asked=[];window.confirm=(q)=>{window.asked.push(q);return true}`); await click('Record the outcome')
  await wait(`${pfPanel}.includes('This server cannot send a free-text SMS at the moment')`, 'what became of the SMS')
  assert.ok(await evaluate(`window.asked[0].includes('by SMS')`))
  assert.equal(followup.calls.length, 2)
  await evaluate(`document.querySelector('fieldset.sp-form').scrollIntoView({block:'center'})`)
  await writeFile(join(scratch, 'pickup-followup.png'), Buffer.from((await command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })).data, 'base64'))
  // the customer calls back: recorded again as reached, the count starts again with 7 days
  await pfRadio('Reached')
  await field('fieldset.sp-form textarea', 'Customer called back, comes on Friday')
  await click('Record the outcome')
  await wait(`document.body.textContent.includes('The customer was reached.')`, 'reached recorded')
  assert.equal(followup.calls[2].result, 'CONTACTED')
  // the Staff in charge do not record it (Manager only), and the customer's own page carries the last moment
  await role('STAFF'); await goto(); await wait(`document.querySelector('.fulfillment')!==null`, 'staff view')
  assert.equal(await evaluate(`document.body.textContent.includes('Waiting to be collected')`), false, 'the follow-up panel is the Manager\'s')
  order.pickup_cancel_at = followup.mark.cancel_at
  await role('CUSTOMER'); await goto('/orders/42/review')
  await wait(`document.body.textContent.includes('Last moment to collect:') && document.body.textContent.includes('the order is cancelled and nothing is refunded')`, 'the customer sees the last moment')
  order.pickup_cancel_at = null; followup.mark = null; followup.waited = 0
  await role('STAFF'); order.delivery_method='PICKUP'; await goto()
  await wait(`!!(${button('Confirm workshop handover')})`,'pickup panel')
  assert.ok(await evaluate(`(${button('Confirm workshop handover')}).disabled`))
  await field('.sp-form input:not([type])','VH-TEST-SHIPPING')
  await field('.sp-form input[type=tel]','0909999999')
  await check('I checked the order code and handed')
  await click('Confirm workshop handover')
  await wait(`document.body.textContent.includes('The phone does not match')`,'phone mismatch feedback')
  assert.equal(order.order_status,'READY_TO_DELIVER')
  await field('.sp-form input[type=tel]','0901234567')
  await click('Confirm workshop handover')
  await wait(`document.body.textContent.includes('Workshop handover confirmed.')`,'pickup complete')
  assert.equal(order.order_status,'COMPLETED')
  for(const lang of ['vi','ja']) {
    await evaluate(`localStorage.setItem('aivhrs-lang',${JSON.stringify(lang)})`)
    await command('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true})
    await goto(); await wait(`document.querySelector('.fulfillment')!==null`,'translated fulfillment')
    assert.equal(await evaluate(`document.body.textContent.includes('sp.')`),false)
    assert.ok(await evaluate('document.documentElement.scrollWidth <= 391'),'Staff mobile overflow')
    assert.ok(await evaluate('document.querySelector(".main2").getBoundingClientRect().top < 350'),'Mobile rail must not leave a viewport of blank space')
    const screenshot=await command('Page.captureScreenshot',{format:'png',captureBeyondViewport:false})
    await writeFile(join(scratch,`pickup-${lang}-mobile.png`),Buffer.from(screenshot.data,'base64'))
  }
  await evaluate(`localStorage.setItem('aivhrs-lang','en')`)
  await role('CUSTOMER'); await goto('/orders/42/review')
  await wait(`!!(${button('Confirm I received the product')})`,'customer receipt')
  await check('I have physically received'); await click('Confirm I received the product')
  await wait(`document.body.textContent.includes('You confirmed receipt at')`,'receipt recorded')
  assert.equal(order.order_status,'COMPLETED')
  assert.ok(order.received_confirmed_at)
  order.delivery_method='DELIVERY'; shipments.push({id:150,order_id:42,carrier:'GHTK',service_code:'STANDARD',waybill_code:'MOCK-CUSTOMER-150',status:'DELIVERED',fee:'30000',mode:'MOCK',eta:now,created_at:now,picked_up_at:now,delivered_at:now,tracking_url:null})
  await goto('/orders/42/review'); await wait(`document.body.textContent.includes('MOCK-CUSTOMER-150')`,'customer tracking')
  assert.deepEqual(errors,[])
  console.log('PASS: create, label, cancel with reason, replacement, mock pickup, failed/returned delivery, switch to collection and retry, Manager closes a stuck order, Manager records the call for an order overdue for collection (in time, overdue, not reached, reached again, the last moment on the customer page), Staff cancel an accepted order, delivery completion, real shipment controls, unpaid/error guards, Manager read-only, pickup phone mismatch and completion, customer tracking/receipt, vi/ja and mobile. All API calls used local fixtures; backend and real orders were not modified.')
  console.log('Screenshots: '+scratch)
} finally { ws?.close(); browser?.kill(); server.closeAllConnections(); server.close() }
