// Staff, OT-1: the system's sketch and InkSight's side by side, from loading to choosing one. Real Chromium, fixture API.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, mkdtemp, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { closeBrowserOnStop } from './close-browser-on-stop.mjs'

// Answering a request the page dropped while it navigated ("Invalid InterceptionId"), or one still pending when the browser
// closed at the end ("CDP timeout: Fetch.*"), is not a failure of the screen, so it must not stop the check (CI 2026-12-07).
const harmless = (e) => /Invalid InterceptionId|CDP timeout: Fetch\./.test(String(e?.message))
process.on('unhandledRejection', (e) => { if (!harmless(e)) throw e })
// An async WebSocket listener that rejects reaches Node as an uncaught exception, not as an unhandled rejection.
process.on('uncaughtException', (e) => { if (harmless(e)) return; console.error(e); process.exit(1) })

const root = fileURLToPath(new URL('../', import.meta.url))
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-inksight-'))
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const now = new Date().toISOString()
const order = {
  id: 1, code: 'VHRS-001', customer_name: 'Customer 1', assigned_staff_id: 17, order_status: 'ACCEPTED', order_type: 'OT1_COPY_RESTORE',
  production_status: 'NOT_STARTED', quantity: 1, workshop_suggest_materials: true, submitted_at: now, created_at: now, inputs: [],
}
const sketch = (version) => ({
  id: version, version, similarity_score: '93.5', suggested_complexity: null, estimated_writing_sec: 300, total_stroke_mm: '900', pen_lift_count: 40,
  approach_note: null, is_final: false, created_at: now, image_urls: [`https://storage.example.test/system-v${version}.svg`], warnings: [],
})
const SHEET = '<svg xmlns="http://www.w3.org/2000/svg" width="420" height="594"><rect width="420" height="594" fill="#fbfaf5"/><path d="M40 90q30-50 60 0t60 0 60 0 60 0M40 170q30-50 60 0t60 0 60 0" fill="none" stroke="#223a8c" stroke-width="4"/></svg>'
let sketches, job, pendings, posts
const reset = (over = {}) => {
  sketches = [sketch(1)]; pendings = 0; posts = []
  job = { state: 'RUNNING', mode: 'inksight', reason: null, worker_alive: true, allowed: true, available: false, words: null, used: null, ...over }
}
reset()
const strokeOrder = (version) => version > 1
  ? { state: 'NOT_APPLICABLE', mode: 'inksight', reason: 'ALREADY_ORDERED', worker_alive: true, ink: { allowed: true, available: false, words: null, words_used: null, preview_urls: [] } }
  : { state: job.state, mode: job.mode, reason: job.reason, worker_alive: job.worker_alive, words: job.orderWords ?? null, words_changed: job.changed ?? null,
      ink: { allowed: job.allowed, available: job.available, words: job.words, words_used: job.used, preview_urls: job.available ? ['https://storage.example.test/inksight.svg'] : [] } }
const server = createServer(async (req, res) => {
  try {
    const path = new URL(req.url, 'http://localhost').pathname
    const target = path.startsWith('/assets/') ? join(root, 'dist', path) : join(root, 'dist/index.html')
    assert.ok(resolve(target).startsWith(resolve(root, 'dist')))
    res.setHeader('Content-Type', ({ '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml' })[extname(target)] || 'text/html')
    res.end(await readFile(target))
  } catch { res.statusCode = 404; res.end() }
})
await new Promise((r) => server.listen(0, '127.0.0.1', r))
const port = server.address().port
let browser, ws
const errors = []
try {
  browser = spawn(process.env.TECH_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', ['--headless=new', '--no-sandbox', '--disable-extensions', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0', `--user-data-dir=${scratch}`, 'about:blank'], { windowsHide: true, stdio: 'ignore' })
  closeBrowserOnStop(browser)
  let debugPort
  for (let n = 0; n < 600; n++) { try { debugPort = Number((await readFile(join(scratch, 'DevToolsActivePort'), 'utf8')).split('\n')[0]); break } catch { await sleep(100) } }
  assert.ok(debugPort)
  const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json()
  ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl)
  await new Promise((r, reject) => { ws.onopen = r; ws.onerror = reject })
  let next = 0
  const pending = new Map()
  const command = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++next
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('CDP timeout ' + method)) }, 15000)
    pending.set(id, { method, resolve: (v) => { clearTimeout(timer); resolve(v) }, reject: (e) => { clearTimeout(timer); reject(e) } })
    ws.send(JSON.stringify({ id, method, params }))
  })
  const fulfill = (id, data, status = 200, type = 'application/json') => command('Fetch.fulfillRequest', { requestId: id, responseCode: status, responseHeaders: [{ name: 'Content-Type', value: type }, { name: 'Access-Control-Allow-Origin', value: '*' }, { name: 'Access-Control-Allow-Headers', value: '*' }, { name: 'Access-Control-Allow-Methods', value: '*' }], body: Buffer.from(typeof data === 'string' ? data : JSON.stringify(data)).toString('base64') })
  ws.onmessage = async (event) => {
    const msg = JSON.parse(event.data)
    if (msg.id) { const p = pending.get(msg.id); pending.delete(msg.id); if (p) msg.error && !(p.method.startsWith('Fetch.') && msg.error.message === 'Invalid InterceptionId.') ? p.reject(new Error(JSON.stringify(msg.error))) : p.resolve(msg.result); return }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text)
    if (msg.method !== 'Fetch.requestPaused') return
    const { requestId, request } = msg.params
    const u = new URL(request.url)
    if (u.hostname === '127.0.0.1') return void command('Fetch.continueRequest', { requestId })
    if (request.method === 'OPTIONS') return void fulfill(requestId, {})
    if (u.hostname === 'storage.example.test') return void fulfill(requestId, SHEET, 200, 'image/svg+xml')
    const path = u.pathname.replace('/api/v1', '')
    const at = path.match(/^\/workshop\/orders\/1\/sketches\/(\d+)\/(.+)$/)
    try {
      let data = {}
      if (at) {
        const version = Number(at[1]), what = at[2]
        if (request.method === 'POST') posts.push(what + u.search)
        if (what === 'stroke-order') data = strokeOrder(version)
        else if (what === 'stroke-order/retry') { Object.assign(job, { state: 'RUNNING', reason: null }); data = strokeOrder(version) }
        else if (what === 'stroke-order/adopt') { sketches.push(sketch(2)); data = sketches[1] }
        else if (what === 'finalize') {
          if (pendings > 0 && !u.search) {
            pendings--
            return void fulfill(requestId, { error: { code: 'STROKE_ORDER_PENDING', message: 'Pending', details: { retry_after_seconds: 1, seconds_left: 42 } } }, 409)
          }
          if (u.search || version > 1) { data = sketches[version - 1]; data.is_final = true }
          else { data = { ...sketch(2), is_final: true }; sketches.push(data) }
        }
      }
      else if (path === '/me') data = { id: 17, full_name: 'Staff 17', email: 'staff@example.test', role: 'STAFF', status: 'ACTIVE', addresses: [], created_at: now }
      else if (path === '/workshop/queue-counts') data = { pool: 0, mine: { ACCEPTED: 1 } }
      else if (path === '/workshop/orders') data = { items: u.search.includes('unassigned') ? [] : [order], total: u.search.includes('unassigned') ? 0 : 1, page: 1, page_size: 20 }
      else if (path === '/workshop/orders/1/accept') { order.order_status = 'ACCEPTED'; order.assigned_staff_id = 17; data = order }
      else if (path === '/workshop/orders/1') data = order
      else if (path === '/workshop/orders/1/sketches') data = sketches
      else if (path === '/me/notifications') data = { items: [], unread_count: 0, next_before_id: null }
      else if (path.endsWith('/stream')) return void fulfill(requestId, 'event: ready\ndata: {"unread_count":0}\n\n', 200, 'text/event-stream')
      else if (path.includes('conversations')) data = path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }
      else if (path.endsWith('/messages')) data = { items: [], total: 0, page: 1, page_size: 20, unread: 0, next_before_id: null }
      else if (path === '/workshop/refunds') data = { refunds: [], orphans: [] }
      else if (path === '/workshop/orders/1/customer-sketch') data = null
      else if (path.startsWith('/catalog/') || path.endsWith('/change-requests') || path.endsWith('/quotations')) data = []
      await fulfill(requestId, data)
    } catch (error) { errors.push(error.stack); await fulfill(requestId, { error: { code: 'FIXTURE', message: error.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable'); await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  await command('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.setItem('aivhrs-auth',JSON.stringify({access:'fixture',refresh:'fixture'}));if(!localStorage.getItem('aivhrs-user'))localStorage.setItem('aivhrs-user',JSON.stringify({id:17,name:'Staff A',role:'staff',apiRole:'STAFF'}));if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','vi');` })
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 120; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}\n${await evaluate('document.body.innerText')}`) }
  const goto = async (path) => { await command('Page.navigate', { url: `http://127.0.0.1:${port}${path}` }); await sleep(200); await wait(`!!document.querySelector('.ws-staff')`, 'Staff frame') }
  const click = async (selector) => { await wait(`!!document.querySelector(${JSON.stringify(selector)})`, selector); await evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`) }

  const open = async () => { await goto('/staff/review/1'); await wait(`!!document.querySelector('.wk-sketch')`, 'sketch card') }
  const text = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)})?.textContent ?? ''`)
  const shoot = async (name) => {
    await evaluate(`document.querySelector('.wk-sketch').scrollIntoView({block:'start'})`); await sleep(400)
    const shot = await command('Page.captureScreenshot', { format: 'png' }); await writeFile(join(scratch, `${name}.png`), Buffer.from(shot.data, 'base64'))
  }
  const LEFT = '.wk-ink-pair>.wk-sketch-paper:first-child', RIGHT = '.wk-ink-pair>.wk-sketch-paper:last-child'
  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })

  // Loading beside the system's sketch, then the picture by itself, at the same place and size.
  await open()
  await wait(`!!document.querySelector('.wk-ink-blank.live')`, 'InkSight box is loading')
  await wait(`document.querySelector('.wk-ink-blank img').naturalWidth>0`, 'faded sheet')
  const boxOf = (s) => evaluate(`(()=>{const r=document.querySelector(${JSON.stringify(s)}).getBoundingClientRect();return [r.left,r.width,r.height,r.top].map(Math.round)})()`)
  const ours = await boxOf('.wk-ink-pair .wk-sketch-open'), blank = await boxOf('.wk-ink-blank')
  assert.ok(blank[0] >= ours[0] + ours[1], 'side by side')
  assert.ok(Math.abs(blank[2] - ours[2]) <= 2, 'same height while loading')
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('${RIGHT} .wk-sketch-actions button')].map(b=>b.disabled)`), [true, true], 'nothing to edit or finalize yet')
  assert.match(await text(LEFT), /không chọn được bản InkSight nữa/, 'says what finalizing now means')
  await shoot('loading')
  Object.assign(job, { state: 'READY', available: true, words: 20, used: 16 })
  await wait(`!!document.querySelector('${RIGHT} .wk-sketch-open')`, 'picture arrives without a reload')
  await wait(`document.querySelector('${RIGHT} img').naturalWidth>0`, 'picture loaded')
  assert.deepEqual((await boxOf(`${RIGHT} .wk-sketch-open`)).slice(0, 3), blank.slice(0, 3), 'nothing moves when the picture lands')
  assert.match(await text(RIGHT), /16\/20/)
  await shoot('ready')
  const rows = [await boxOf(`${LEFT} .wk-sketch-actions`), await boxOf(`${RIGHT} .wk-sketch-actions`)]
  assert.equal(rows[0][3], rows[1][3], 'the buttons of both versions are on one line')
  await click(`${RIGHT} .vh-btn--primary`)
  await wait(`document.querySelectorAll('.wk-sketch').length===2 && !!document.querySelector('.wk-sketch.final')`, 'chosen version is listed and final')
  assert.deepEqual(posts, ['stroke-order/adopt', 'finalize'])
  assert.match(await text('.wk-ink-notice'), /chốt phiên bản 2/)
  assert.match(await text('.wk-sketch.final'), /phiên bản 2/)
  assert.equal(await evaluate(`document.querySelectorAll('.wk-ink-pair').length`), 0)

  // The GPU machine is off; then no version, and asked for again.
  reset({ state: 'PENDING', worker_alive: false })
  await open()
  await wait(`document.querySelector('.wk-ink-blank')?.textContent.includes('đang tắt')`, 'machine off')
  assert.equal(await evaluate(`!!document.querySelector('.wk-ink-blank.live')`), false, 'no loading while nothing works')
  reset({ state: 'FAILED', reason: 'WORKER' })
  await open()
  await click(`${RIGHT} .vh-btn`)
  await wait(`!!document.querySelector('.wk-ink-blank.live')`, 'loading again after a retry')

  // Finalizing waits by itself, and can go on without waiting.
  reset(); pendings = 2
  await open()
  await wait(`!!document.querySelector('.wk-ink-pair')`, 'pair')
  await click(`${LEFT} .vh-btn--primary`)
  await wait(`document.querySelector('.wk-ink-wait')?.textContent.includes('42')`, 'waiting with the time left')
  await shoot('waiting')
  await wait(`document.querySelector('.wk-ink-notice').textContent.includes('Đã chốt phiên bản 2')`, 'finalized by itself')
  assert.equal(posts.filter((p) => p === 'finalize').length, 3)
  reset(); pendings = 99
  await open()
  await click(`${LEFT} .vh-btn--primary`)
  await click('.wk-ink-wait .vh-btn--primary')
  await wait(`!!document.querySelector('.wk-sketch.final')`, 'finalized without waiting')
  assert.ok(posts.includes('finalize?skip_stroke_order=true'))

  // A faithful restoration: both boxes too, but only the order of the strokes changes, so there is nothing to choose.
  reset({ allowed: false })
  await open()
  await wait(`document.querySelector('.wk-ink-blank.live')?.textContent.includes('xếp thứ tự nét')`, 'faithful: loading')
  Object.assign(job, { state: 'READY', orderWords: 13, changed: 8 })
  await wait(`document.querySelector('${RIGHT}').textContent.includes('8/13')`, 'faithful: what changed')
  assert.equal(await evaluate(`document.querySelector('${RIGHT} img').src===document.querySelector('.wk-ink-pair img').src`), true, 'the same picture')
  await shoot('faithful')
  await click(`${RIGHT} .vh-btn--primary`)
  await wait(`document.querySelector('.wk-ink-notice').textContent.includes('Đã chốt phiên bản 2')`, 'faithful: InkSight order finalized')
  assert.deepEqual(posts, ['finalize'])
  reset({ allowed: false, state: 'READY', orderWords: 13, changed: 8 })
  await open()
  await click(`${LEFT} .vh-btn--primary`)
  await wait(`!!document.querySelector('.wk-sketch.final')`, 'faithful: system order finalized')
  assert.deepEqual(posts, ['finalize?skip_stroke_order=true'], 'the system version keeps its own order')

  // Accepting: the page goes on at the sketch box, full width above the two versions; the way out is last.
  reset(); order.order_status = 'SUBMITTED'; order.assigned_staff_id = null
  await goto('/staff/review/1')
  await click('.wk-intake .vh-btn--primary')
  await wait(`document.querySelectorAll('#staff-sketch-tools button').length===2 && !!document.querySelector('.wk-ink-pair')`, 'sketch buttons')
  assert.equal(await evaluate(`!!document.querySelector('.wk-intake')`), false, 'intake buttons are gone')
  assert.ok(await evaluate(`document.querySelector('.wk-order').lastElementChild.matches('.wk-exits')`), 'cancelling is last')
  const tools = await boxOf('#staff-sketch-tools'), versions = await boxOf('.wk-versions'), facts = await boxOf('.wk-top')
  assert.deepEqual([tools[0], tools[1]], [versions[0], versions[1]], 'as wide as the versions')
  assert.ok(facts[3] + facts[2] <= tools[3] && tools[3] + tools[2] <= versions[3], 'between the order and the versions')
  await click('.cd-fab')
  await wait(`document.querySelector('.cd-panel--thread')?.textContent.includes('VHRS-001')`, 'the round button opens the chat of this order')
  await click('.cd-fab')
  assert.equal(await evaluate(`!!document.querySelector('input[type=file]')`), false, 'no trajectory upload')
  await sleep(900)
  const top = await boxOf('#staff-sketch')
  assert.ok(top[3] >= 0 && top[3] < 500, `the versions are in view (${top[3]})`)
  const shootTools = async (name) => { await evaluate(`document.querySelector('#staff-sketch-tools').scrollIntoView({block:'center'})`); await sleep(400); const shot = await command('Page.captureScreenshot', { format: 'png' }); await writeFile(join(scratch, `${name}.png`), Buffer.from(shot.data, 'base64')) }
  await shootTools('tools')

  reset()
  for (const lang of ['vi', 'en', 'ja']) for (const theme of ['light', 'dark']) for (const width of [1440, 390]) {
    await evaluate(`localStorage.setItem('aivhrs-lang','${lang}');localStorage.setItem('aivhrs-theme','${theme}')`)
    await command('Emulation.setDeviceMetricsOverride', { width, height: 1000, deviceScaleFactor: 1, mobile: width < 500 })
    await open()
    await wait(`!!document.querySelector('.wk-ink-blank.live')`, 'loading')
    assert.ok(await evaluate(`document.documentElement.scrollWidth<=innerWidth+1`), `No overflow ${lang} ${theme} ${width}`)
    assert.ok(await evaluate(`(()=>{const p=document.querySelector('.wk-ink-blank>div');return p.scrollHeight<=p.clientHeight+1&&p.scrollWidth<=p.clientWidth+1})()`), `Text fits ${lang} ${width}`)
    assert.ok(await evaluate(`[...document.querySelectorAll('.wk-order .vh-btn')].every(b=>b.scrollWidth<=b.clientWidth+1)`), `Buttons fit ${lang} ${width}`)
    // The way out: its red button is clear of the round chat button at the end of the page, closed and open.
    const end = async (name) => { await evaluate(`(()=>{let e=document.querySelector('.wk-exits');while((e=e.parentElement))e.scrollTop=e.scrollHeight})()`); await sleep(300); const shot = await command('Page.captureScreenshot', { format: 'png' }); await writeFile(join(scratch, `${name}.png`), Buffer.from(shot.data, 'base64')) }
    if (lang !== 'en') await end(`exit-${lang}-${theme}-${width}`)
    else await evaluate(`(()=>{let e=document.querySelector('.wk-exits');while((e=e.parentElement))e.scrollTop=e.scrollHeight})()`)
    assert.ok(await evaluate(`document.querySelector('.wk-exits').getBoundingClientRect().bottom<=document.querySelector('.cd-fab').getBoundingClientRect().top+1`), `Chat button off the card ${lang} ${width}`)
    const red = () => evaluate(`(()=>{const c=getComputedStyle(document.querySelector('.wk-exits .wk-danger'));const [r,g]=(c.backgroundColor+c.color).match(/\\d+/g).map(Number);const t=c.color.match(/\\d+/g).map(Number);return r-g>60||t[0]-t[1]>60})()`)
    assert.ok(await red(), `The button is red ${lang} ${theme}`)
    if (lang === 'vi') { await click('.wk-exits .wk-danger'); await wait(`!!document.querySelector('.wk-exits textarea')`, 'reason form'); assert.ok(await red(), `Confirming is red ${theme}`); await end(`exit-open-${lang}-${theme}-${width}`) }
    if (lang !== 'en') { await shoot(`${lang}-${theme}-${width}`); await shootTools(`tools-${lang}-${theme}-${width}`) }
  }
  assert.deepEqual(errors, [])
  console.log('PASS: InkSight beside the system sketch: loading, arrival, choosing, machine off, retry, finalize wait/skip, faithful, en/vi/ja light/dark desktop/mobile. Screenshots: ' + scratch)
} finally { ws?.close(); browser?.kill(); server.closeAllConnections(); server.close() }
