// Real Edge DOM test of Create Order's draw mode on the materials step (2026-12-08): before any sketch exists, the right-hand
// box draws the customer's strokes on the chosen paper's colour (`tone_hex`), in the chosen ink and pen width, and follows
// a change of paper. Every API call intercepted. Run `npm run build` first.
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
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-draw-paper-browser-'))
const shots = process.env.DRAW_PAPER_SHOTS || scratch
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-12-08T03:00:00Z'

const state = { paper: 2, status: 'DRAFT' }
const log = []
const STROKES = [{ points: [{ x: 20, y: 30 }, { x: 60, y: 40 }, { x: 90, y: 30 }] }, { points: [{ x: 30, y: 80 }, { x: 80, y: 90 }] }]
const order = () => ({
  id: 89, code: 'VH-DR-1', order_type: 'OT3_TEMPLATE', order_status: state.status, production_status: 'NOT_STARTED',
  paper_type_id: state.paper, pen_type_id: 1, ink_color_id: 1, workshop_suggest_materials: false, quantity: 1, char_count: null,
  estimated_price_min: '10000', estimated_price_max: '10000', customer_note: null, info_request_note: null, reject_reason: null, reject_note: null,
  eta: null, last_saved_at: now, submitted_at: null, created_at: now, warnings: [],
  inputs: [{ id: 5, kind: 'CANVAS', sort_order: 1, mime_type: null, file_size_bytes: null, quality_result: null, is_quality_warning: false,
    rotation_deg: 0, crop_box: null, text_content: null, template_id: null, font_size_mm: null, alignment: null,
    canvas_data: { strokes: STROKES, width_mm: 148, height_mm: 210 } }],
})
/** A sent restoration order (OT-1): its photo and the sketch drawn from it. */
const restoreOrder = () => ({
  ...order(), id: 90, code: 'VH-RS-1', order_type: 'OT1_COPY_RESTORE', order_status: 'SUBMITTED', submitted_at: now,
  inputs: [{ ...order().inputs[0], id: 6, kind: 'ORIGINAL_IMAGE', mime_type: 'image/png', canvas_data: null }],
})
const PAPERS = [
  { id: 1, code: 'P1', name: 'Giấy trắng A5', gsm: 100, surface: 'SMOOTH', size: 'A5', unit_price: '1000', tone_hex: '#fbfaf5' },
  { id: 2, code: 'P2', name: 'Giấy màu tím A4', gsm: 100, surface: 'SMOOTH', size: 'A4', unit_price: '5000', tone_hex: '#8a7fb0' },
  { id: 3, code: 'P3', name: 'Giấy kraft mẫu 1 A5', gsm: 100, surface: 'SMOOTH', size: 'A5', unit_price: '10000', tone_hex: '#b6946a', face_url: 'https://media.test/papers/3/face.png' },
]
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')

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
function answer(method, host, path, query, postData) {
  if (host === 'media.test') return [PNG, 200, 'image/png']
  if (path === '/me') return [{ id: 17, email: 'test@example.test', full_name: 'Browser Test', role: 'CUSTOMER', status: 'ACTIVE', addresses: [], created_at: now }]
  if (path === '/studio/assistant/status') return [{ enabled: false, available: false, providers: [], messages_left_today: 0, daily_message_limit: 30, sends_photos: false }]
  if (path === '/catalog/papers') return [PAPERS]
  if (path === '/catalog/pens') return [[{ id: 1, code: 'G1', name: 'Ballpoint 0.7 mm', category: 'BALLPOINT', stroke_width_mm: '0.7', surcharge: '0' }]]
  if (path === '/catalog/pens/1/inks') return [[{ id: 1, pen_type_id: 1, name: 'Cam Chịu', hex_code: '#f5a623', unit_price: '0' }]]
  if (path.startsWith('/catalog/')) return [[]]
  if (path === '/pricing/estimate') return [{ chars_min: 0, chars_max: 0, price_min: '10000', price_max: '10000', min_deposit_pct: '50', basis: 'IMAGE_ESTIMATE', materials_priced: true }]
  if (path.includes('notifications')) return [{ items: [], total: 0, unread_count: 0 }]
  if (path.includes('conversations')) return [path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }]
  if (path === '/orders') return [{ items: [order()], total: 1, page: 1, page_size: 20 }]
  if (path === '/orders/89' && method === 'PATCH') { const b = JSON.parse(postData || '{}'); if (b.paper_type_id) state.paper = b.paper_type_id; return [order()] }
  if (path === '/orders/89') return [order()]
  if (path === '/orders/89/sketch') return [{ error: { code: 'SKETCH_NOT_GENERATED', message: 'No sketch' } }, 404]
  if (path === '/orders/90') return [restoreOrder()]
  if (path === '/orders/90/sketch') return [{ revision: { id: 9 }, can_undo: false, can_redo: false, inputs_changed: false, document: { pages: [{ no: 1, width_mm: 148, height_mm: 210 }] } }]
  if (path === '/orders/90/sketch/preview') return [PNG, 200, 'image/png']
  if (path === '/orders/90/inputs/6/file') return [{ url: 'https://media.test/orders/90/photo.png' }]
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
      const [data, code = 200, mime = 'application/json'] = answer(request.method, u.hostname, path, u.searchParams, request.postData)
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
  const sheet = () => evaluate(`(() => { const s = document.querySelector('.co-rail .co-preview svg.opv-svg'); if (!s) return null; const l = s.querySelector('polyline'); return { bg: getComputedStyle(s).backgroundColor, stroke: l?.getAttribute('stroke'), width: l?.getAttribute('stroke-width') } })()`)
  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/create-order/draft/89` })
  await wait(`!!document.querySelector('.co-rail .co-preview svg.opv-svg polyline')`, 'drawing in the sketch box')
  // The inks of the chosen pen arrive in a later request than the order and the papers, and until then the drawing is in
  // the default ink: wait for the ink before reading the sheet (CI 2026-12-10 read it in between, twice).
  await wait(`document.querySelector('.co-rail .co-preview svg.opv-svg polyline')?.getAttribute('stroke') === '#f5a623'`, 'drawing in the chosen ink')
  const s = await sheet()
  assert.equal(s.bg, 'rgb(138, 127, 176)', 'the drawing lies on the chosen paper colour')
  assert.equal(s.stroke, '#f5a623', 'in the chosen ink')
  assert.equal(s.width, '0.7', 'in the chosen pen width')
  await shot('draw-paper-1-purple.png', '.co-rail')

  // Picking another paper on the materials step repaints the sheet.
  await evaluate(`document.querySelectorAll('.co-step')[1]?.click()`)
  await wait(`[...document.querySelectorAll('button')].some(b => b.textContent.includes('White paper A5'))`, 'materials step')
  await evaluate(`[...document.querySelectorAll('button')].filter(b => b.textContent.includes('White paper A5')).at(-1)?.click()`)
  await wait(`getComputedStyle(document.querySelector('.co-rail .co-preview svg.opv-svg')).backgroundColor === 'rgb(251, 250, 245)'`, 'paper change follows')
  await shot('draw-paper-2-white.png', '.co-rail')

  // A paper with a picture of its sheet (`face_url`): the drawing lies on that picture.
  await evaluate(`[...document.querySelectorAll('button')].filter(b => b.textContent.includes('Giấy kraft mẫu 1 A5')).at(-1)?.click()`)
  await wait(`getComputedStyle(document.querySelector('.co-rail .co-preview svg.opv-svg')).backgroundImage.includes('media.test/papers/3/face.png')`, 'paper face under the drawing')
  await shot('draw-paper-3-face.png', '.co-rail')

  // The sent order's page shows the drawing on the same sheet (owner 2026-12-08: it was white).
  state.status = 'SUBMITTED'; state.paper = 3
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/orders/89/review` })
  await wait(`!!document.querySelector('svg.opv-svg polyline')`, 'drawing on the order page')
  // Paper and ink arrive after the order here too: wait for each instead of reading the first drawing.
  await wait(`getComputedStyle(document.querySelector('svg.opv-svg')).backgroundImage.includes('media.test/papers/3/face.png')`, 'order page: drawing on the paper picture')
  await wait(`document.querySelector('svg.opv-svg polyline')?.getAttribute('stroke') === '#f5a623'`, 'order page: drawing in the chosen ink')
  await sleep(1800); await shot('draw-paper-4-order-page.png')

  // A sent restoration order shows the customer one picture, the piece they will get (owner 2026-12-24): the sketch, not
  // the photo beside it, and never the photo first while the sketch loads.
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/orders/90/review` })
  await wait(`document.body.innerText.includes('VH-RS-1') && !!document.querySelector('.opv')`, 'the restoration order page')
  for (let i = 0; i < 40; i++) {
    assert.equal(await evaluate(`!!document.querySelector('.opv image, .opv img[src*="photo.png"]')`), false, 'the photo is never shown to the customer')
    if (await evaluate(`!!document.querySelector('.opv img.opv-img[src^="blob:"]')`)) break
    await sleep(50)
  }
  await wait(`!!document.querySelector('.opv img.opv-img[src^="blob:"]')`, 'the restored sketch on the order page')
  await sleep(600)
  assert.equal(await evaluate(`document.querySelector('.opv').children.length`), 1, 'one picture on the order page')
  assert.equal(await evaluate(`!!document.querySelector('.opv image, .opv img[src*="photo.png"]')`), false, 'no photo beside the sketch')
  await shot('draw-paper-5-restore-one-picture.png')

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: draw mode drawing (Create Order sketch box and the sent order page: strokes on the chosen paper colour or its sheet picture, in the chosen ink and pen width; a paper change repaints it); a sent restoration order shows the customer only its sketch. All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
