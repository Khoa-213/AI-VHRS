// Real Chromium DOM test of the customer's own handwriting (OT-2), every API call intercepted (no backend, no data).
// Covers: Account > My handwriting (list, create), the writer (three pages of boxes, writing a box with a pen in the large
// pad, Next, the page saved as strokes in millimetres when the pad closes, the backend's box states, a page from a photo with
// the letters the reader did not accept listed, Send to the workshop),
// and Create Order's "Written with" (my approved handwriting makes an OT-2 order, the text carries handwriting_style_id,
// "Preview in my hand" draws the sketch), then vi / ja at desktop and phone width. Run `npm run build` first.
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
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-handwriting-browser-'))
const shots = process.env.HW_SHOTS || scratch
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-12-05T00:00:00Z'
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')

// The sheet as the backend lays it out: 3 pages of 8 x 9 boxes (the last page shorter), 20 mm boxes, baseline 14, x-height 6.
const CHARS = [...'abcdefghijklmnopqrstuvwxyzơưđ'].flatMap((c) => [c, c, c]).concat([...'ABCDEFGHIJKLMNOPQRSTUVWXYZƠƯĐ'].flatMap((c) => [c, c]), [...'0123456789'].flatMap((c) => [c, c]), [...'.,?!:;-()"\''], [...'áàảãạăâêô'].flatMap((c) => [c, c]))
const cells = CHARS.map((char, k) => ({ id: `p${Math.floor(k / 72) + 1}c${String(k % 72).padStart(2, '0')}`, page: Math.floor(k / 72) + 1, index: k % 72, char, row: Math.floor((k % 72) / 8), col: k % 8 }))
const layout = { sheet_version: 'SHEET_V1', pages: 3, box_mm: 20, baseline_mm: 14, x_height_mm: 6, cols: 8, cells }

const state = { stored: 0, styles: [], nextStyle: 5, drawn: {}, puts: [], submitted: false, order: null, texts: [], sketch: null, generated: 0 }
const styleOut = (s) => ({
  id: s.id, name: s.name, status: s.status, sheet_version: 'SHEET_V1', right_to_use_confirmed: true, keep_consent: false,
  coverage_pct: s.pages.length ? 100 : 0, missing: [], issues: s.issues ?? [], review_note: null, submitted_at: null, approved_at: null,
  created_at: now, pages_total: 3, pages: s.pages.map((n) => ({ page_no: n, uploaded_at: now, cells: { OK: 72, EMPTY: 0, OVERFLOW: 0, NOISY: 0, MARKS_UNCLEAR: 0 } })),
})
const newOrder = () => ({
  id: 88, code: 'VH-RS-1', order_type: 'OT3_TEMPLATE', order_status: 'DRAFT', production_status: 'NOT_STARTED',
  paper_type_id: null, pen_type_id: null, ink_color_id: null, workshop_suggest_materials: false, quantity: 1, char_count: null,
  estimated_price_min: null, estimated_price_max: null, customer_note: null, info_request_note: null, reject_reason: null, reject_note: null,
  eta: null, last_saved_at: now, submitted_at: null, created_at: now, inputs: [], warnings: [],
})
const sketchOut = () => ({
  revision: { id: 41, seq: 1, parent_id: null, author: 'ENGINE', note: null, created_at: now },
  is_current: true, can_undo: false, can_redo: false, inputs_changed: false, limits: {}, warnings: [],
  document: { pages: [{ no: 1, width_mm: 148, height_mm: 210, strokes: [{ id: 's1', kind: 'base', points: [[20, 30], [60, 32]] }], words: [], lines: [], paragraphs: [] }] },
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
const log = []

function answer(method, host, path, postData) {
  if (host === 'storage.test') { state.stored++; return [{}] }       // the signed storage link of a sheet photo
  const body = postData ? JSON.parse(postData) : {}
  if (path === '/me') return [{ id: 17, email: 'test@example.test', full_name: 'Browser Test', role: 'CUSTOMER', status: 'ACTIVE', addresses: [], created_at: now }]
  if (path === '/studio/assistant/status') return [{ enabled: false, available: false, providers: [], messages_left_today: 0, daily_message_limit: 30, sends_photos: false }]
  if (path.includes('notifications')) return [{ items: [], total: 0, unread_count: 0 }]
  if (path.includes('conversations')) return [path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }]
  if (path === '/orders/ai-photo-check/info') return [{ enabled: false, available: false, providers: [], consent_text: '' }]
  // styles
  if (path === '/styles/sheet-layout') return [layout]
  if (path === '/styles/sheet.pdf') return ['%PDF-1.4 test', 200, 'application/pdf']
  if (path === '/styles' && method === 'POST') { const s = { id: state.nextStyle++, name: body.name, status: 'DRAFT', pages: [] }; state.styles.push(s); return [styleOut(s), 201] }
  if (path === '/styles') return [state.styles.map(styleOut)]
  const one = /^\/styles\/(\d+)$/.exec(path)
  if (one) { const s = state.styles.find((x) => x.id === Number(one[1])); return s ? [styleOut(s)] : [{ error: { code: 'STYLE_NOT_FOUND', message: 'x' } }, 404] }
  const drawn = /^\/styles\/(\d+)\/pages\/(\d+)\/drawn$/.exec(path)
  if (drawn && method === 'GET') { const d = state.drawn[`${drawn[1]}-${drawn[2]}`]; return [d ? { page_no: Number(drawn[2]), pen_width_mm: 0.5, cells: d } : null] }
  if (drawn && method === 'PUT') {
    const s = state.styles.find((x) => x.id === Number(drawn[1]))
    state.puts.push({ page: Number(drawn[2]), body })
    state.drawn[`${drawn[1]}-${drawn[2]}`] = body.cells
    const got = Object.fromEntries(body.cells.map((c) => [c.cell, c.strokes]))
    const out = cells.filter((c) => c.page === Number(drawn[2])).map((c) => {
      const st = got[c.id]
      const over = st?.some((s) => s.some(([x, y]) => x < 0 || y < 0 || x > 20 || y > 20))
      return { cell: c.id, char: c.char, status: !st?.length ? 'EMPTY' : over ? 'OVERFLOW' : 'OK' }
    })
    // the fake workshop is kind: one saved page marks every page done, so Send can be tried
    s.pages = [1, 2, 3]
    s.issues = out.filter((c) => c.status !== 'OK' && c.status !== 'EMPTY').map((c) => ({ cell: c.cell, char: c.char, status: c.status }))
    return [{ page_no: Number(drawn[2]), cells: out }]
  }
  // a photo of a printed page: the fake reader cannot use the first box (empty) and the fourth (noisy) of the page
  const ticket = /^\/styles\/(\d+)\/pages\/(\d+)\/upload-url$/.exec(path)
  if (ticket) return [{ upload_id: 'u1', upload_url: 'https://storage.test/u1', method: 'PUT' }]
  const confirm = /^\/styles\/(\d+)\/pages\/(\d+)\/confirm$/.exec(path)
  if (confirm) {
    const s = state.styles.find((x) => x.id === Number(confirm[1]))
    const out = cells.filter((c) => c.page === Number(confirm[2])).map((c) => ({ cell: c.id, char: c.char, status: c.index === 0 ? 'EMPTY' : c.index === 3 ? 'NOISY' : 'OK' }))
    delete state.drawn[`${confirm[1]}-${confirm[2]}`]
    s.issues = out.filter((c) => c.status !== 'OK')                  // as the backend: empty boxes are issues too
    return [{ page_no: Number(confirm[2]), cells: out }]
  }
  const submit = /^\/styles\/(\d+)\/submit$/.exec(path)
  if (submit) { const s = state.styles.find((x) => x.id === Number(submit[1])); s.status = 'PENDING_REVIEW'; state.submitted = true; return [styleOut(s)] }
  // create order
  if (path === '/catalog/my-styles') return [[{ id: 7, name: 'Chữ của tôi', status: 'APPROVED', coverage_pct: '100.00' }]]
  if (path === '/catalog/papers') return [[{ id: 1, code: 'P1', name: 'Paper A5', gsm: 100, surface: 'SMOOTH', size: 'A5', unit_price: '1000' }]]
  if (path === '/catalog/templates') return [[{ id: 3, code: 'T1', name: 'Clean', kind: 'PRINT', preview_url: null }]]
  if (path.startsWith('/catalog/templates/')) return [PNG, 200, 'image/png']
  if (path.startsWith('/catalog/pens')) return [[]]
  if (path === '/pricing/estimate') return [{ chars_min: 0, chars_max: 0, price_min: '10000', price_max: '12000', min_deposit_pct: '50', basis: 'TEXT', materials_priced: false }]
  if (path === '/orders' && method === 'POST') { state.order = { ...newOrder(), order_type: body.order_type }; return [state.order, 201] }
  if (path === '/orders') return [{ items: [], total: 0, page: 1, page_size: 20 }]
  if (path === '/orders/88' && method === 'GET') return [state.order]
  if (path === '/orders/88' && method === 'PATCH') { Object.assign(state.order, body); return [state.order] }
  if (path === '/orders/88/inputs/text') {
    state.texts.push(body)
    const input = { id: 1, kind: 'TEXT_CONTENT', sort_order: 0, mime_type: null, file_size_bytes: null, quality_result: null, is_quality_warning: false, text_content: body.text_content, template_id: body.template_id ?? null, handwriting_style_id: body.handwriting_style_id ?? null, font_size_mm: null, alignment: body.alignment ?? null, layout: body.layout ?? null, canvas_data: null }
    state.order.inputs = [input]
    return [input]
  }
  if (path === '/orders/88/sketch/generate') { state.generated++; state.sketch = sketchOut(); return [state.sketch, 201] }
  if (path === '/orders/88/sketch' && method === 'GET') return state.sketch ? [state.sketch] : [{ error: { code: 'SKETCH_NOT_GENERATED', message: 'No sketch' } }, 404]
  if (path === '/orders/88/sketch/preview') return [PNG, 200, 'image/png']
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
      const [data, code = 200, mime = 'application/json'] = answer(request.method, u.hostname, path, request.postData)
      await fulfill(requestId, data, code, mime)
    } catch (e) { errors.push(e.message); await fulfill(requestId, { error: { code: 'TEST_ERROR', message: e.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  await command('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.setItem('aivhrs-auth',JSON.stringify({access:'test-only',refresh:'test-only'}));localStorage.setItem('aivhrs-user',JSON.stringify({id:17,name:'Browser Test',role:'customer',apiRole:'CUSTOMER'}));if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');` })
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 120; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}\n${errors.join('\n')}\n${log.slice(-12).join('\n')}\n${await evaluate('document.body.innerText')}`) }
  const shot = async (name, selector) => {
    const clip = selector ? await evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.left + scrollX, y: r.top + scrollY, width: r.width, height: r.height, scale: 1 } })()`) : undefined
    const r = await command('Page.captureScreenshot', { format: 'png', ...(clip ? { clip, captureBeyondViewport: true } : {}) })
    const f = join(shots, name); await writeFile(f, Buffer.from(r.data, 'base64')); console.log('Screenshot: ' + f)
  }
  const noOverflow = async (label) => assert.equal(await evaluate('document.documentElement.scrollWidth > innerWidth + 1'), false, `horizontal overflow: ${label}`)
  const text = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)})?.innerText ?? ''`)
  const click = (selector) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.click(); return true })()`)
  const type = (selector, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); const set = Object.getOwnPropertyDescriptor(el.__proto__, 'value').set; set.call(el, ${JSON.stringify(value)}); el.dispatchEvent(new Event('input', { bubbles: true })); return true })()`)
  /** A pen stroke across the pad's canvas: pointer events as a stylus sends them, from (fx, fy) to (tx, ty), fractions of the box. */
  const pen = (fx, fy, tx, ty) => evaluate(`(() => { const c = document.querySelector('.hw-pad canvas'); const r = c.getBoundingClientRect(); const ev = (type, f) => c.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, pointerId: 1, pointerType: 'pen', pressure: 0.6, button: 0, clientX: r.left + r.width * (${fx} + (${tx} - ${fx}) * f), clientY: r.top + r.height * (${fy} + (${ty} - ${fy}) * f) })); ev('pointerdown', 0); for (let i = 1; i <= 8; i++) ev('pointermove', i / 8); ev('pointerup', 1); return true })()`)
  const setLang = async (lang) => { await evaluate(`localStorage.setItem('aivhrs-lang', ${JSON.stringify(lang)})`) }

  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })

  // 1. Account > My handwriting: empty, then a new one.
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/account/styles` })
  await wait(`document.body.innerText.includes('No handwriting yet.')`, 'empty list')
  await click('.ac-h2-row button')
  await wait(`!!document.querySelector('.hs-new input')`, 'new form')
  assert.equal(await evaluate(`document.querySelector('.hs-new button[type=submit]').disabled`), true, 'Create waits for a name and the right to use')
  await type('.hs-new input[type=text], .hs-new input:not([type])', 'Chữ của tôi')
  await click('.hs-check input')
  await wait(`!document.querySelector('.hs-new button[type=submit]').disabled`, 'Create enabled')
  await click('.hs-new button[type=submit]')
  await wait(`location.pathname === '/account/styles/5' && document.querySelectorAll('.hw-box').length === 72`, 'the writer with 72 boxes of page 1')
  assert.equal(await evaluate(`document.querySelectorAll('.hw-tab').length`), 3, 'three pages')
  assert.equal(await text('.hw-bar-note'), '0 of 72 boxes written')
  await shot('hw-1-writer.png')

  // 2. Write the first box with a pen in the pad, go on to the next, close: the page is saved as strokes in millimetres.
  await click('.hw-box')
  await wait(`!!document.querySelector('.hw-pad[open] canvas')`, 'pad open')
  assert.equal(await text('.hw-pad-char'), 'a')
  await pen(0.3, 0.7, 0.6, 0.7)
  await pen(0.6, 0.4, 0.6, 0.7)
  await wait(`!document.querySelector('.hw-pad-row button').disabled`, 'undo enabled after a stroke')
  assert.equal(await evaluate(`[...document.querySelectorAll('.hw-pad-row button')].at(2).disabled`), true, 'no previous box before the first')
  await evaluate(`[...document.querySelectorAll('.hw-pad-row button')].find((b) => b.textContent === 'Next').click()`)
  await wait(`document.querySelector('.hw-pad-char')?.innerText === 'a' && !!document.querySelector('.hw-pad[open]')`, 'next box (a again)')
  await pen(0.2, 0.3, 0.8, 0.8)
  await evaluate(`document.querySelector('.hw-pad').close()`)
  // The writer saves as it goes (a box is saved when the pad moves on, the page again when it closes), so wait for the save
  // that holds both boxes.
  const both = () => state.puts.find((p) => p.body.cells.some((c) => c.cell === 'p1c01'))
  for (let i = 0; i < 50 && !both(); i++) await sleep(100)
  assert.ok(both(), 'the page was saved with both boxes once the pad closed')
  const put = both()
  assert.equal(put.page, 1)
  assert.deepEqual(put.body.cells.map((c) => c.cell), ['p1c00', 'p1c01'])
  assert.equal(put.body.cells[0].strokes.length, 2, 'two strokes in the first box')
  const pts = put.body.cells[0].strokes[0]
  assert.ok(pts.length >= 3 && pts.every(([x, y]) => x >= 0 && x <= 20 && y >= 0 && y <= 20), 'points in millimetres of the 20 mm box')
  assert.ok(Math.abs(pts[0][1] - 14) < 0.6 && Math.abs(pts[0][0] - 6) < 0.6, `first point near (6, 14) mm, got ${pts[0]}`)
  await wait(`document.querySelectorAll('.hw-box--ok').length === 2`, 'two boxes read OK')
  assert.equal(await evaluate(`[...document.querySelectorAll('.hw-bar button')].some((b) => b.textContent === 'Save page' && !b.disabled)`), false, 'nothing left to save')
  await shot('hw-2-written.png', '.hw-grid')

  // 2b. Page 2 from a photo of the printed sheet: the boxes the reader did not accept are listed by their letters.
  await click('.hw-tab:nth-child(2)')
  await wait(`document.querySelector('.hw-tab.on')?.innerText.startsWith('Page 2') && document.querySelector('.hw-box-char')?.innerText === 'y'`, 'page 2')
  assert.equal(await evaluate(`[...document.querySelectorAll('.hw-note--warn')].some((p) => p.innerText.startsWith('Page 2'))`), false, 'no list before the photo')
  const photo = join(scratch, 'page2.png'); await writeFile(photo, PNG)
  const { root: doc } = await command('DOM.getDocument')
  const { nodeId } = await command('DOM.querySelector', { nodeId: doc.nodeId, selector: '.hw-file' })
  await command('DOM.setFileInputFiles', { nodeId, files: [photo] })
  await wait(`[...document.querySelectorAll('.hw-note--warn')].some((p) => p.innerText.startsWith('Page 2'))`, 'missing letters of the photographed page')
  assert.equal(state.stored, 1, 'the photo went to the signed storage link')
  assert.equal(await evaluate(`[...document.querySelectorAll('.hw-note--warn')].find((p) => p.innerText.startsWith('Page 2')).innerText`),
    'Page 2 still has no usable sample for: y z. Tap a box to write it again.')
  assert.ok(await evaluate(`document.body.innerText.includes('This page came from a photo')`), 'the photographed note shows right after the upload')
  await shot('hw-2b-photo.png')
  await click('.hw-tab:nth-child(1)')
  await wait(`document.querySelector('.hw-tab.on')?.innerText.startsWith('Page 1')`, 'back to page 1')

  // 3. Send to the workshop (the fake workshop marks every page done after one save).
  await wait(`!document.querySelector('.hw-bar:last-of-type button').disabled`, 'Send enabled')
  await click('.hw-bar:last-of-type button')
  await wait(`document.body.innerText.includes('The workshop is looking at your handwriting')`, 'pending note')
  assert.ok(state.submitted)
  assert.equal(await evaluate(`document.querySelectorAll('.hw-box:not(:disabled)').length`), 0, 'boxes locked after sending')

  // 4. Create Order: typed words written with my approved handwriting = an OT-2 order; preview draws the sketch.
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/create-order#mode=text` })
  await wait(`!!document.querySelector('.co-src')`, 'Written with')
  assert.match(await text('.co-src'), /My handwriting: Chữ của tôi/)
  await type('textarea', 'Chào bạn')
  await evaluate(`[...document.querySelectorAll('.co-src-opt')].find((b) => b.textContent.includes('Chữ của tôi')).click()`)
  await wait(`!!document.querySelector('#co-src-h')`, 'the own-hand preview panel')
  for (let i = 0; i < 80 && !state.texts.some((b) => b.handwriting_style_id === 7); i++) await sleep(100)
  assert.equal(state.order?.order_type, 'OT2_LEARNED_STYLE', 'the draft is an OT-2 order')
  const saved = state.texts.find((b) => b.handwriting_style_id === 7)
  assert.ok(saved && saved.template_id === null, 'the text carries the style and no template')
  assert.equal(await evaluate(`!!document.querySelector('[role=group][aria-label="Handwriting style"][hidden]')`), true, 'template cards hidden')
  await wait(`!document.querySelector('.co-restore-head button').disabled`, 'Preview enabled')
  await click('.co-restore-head button')
  await wait(`!!document.querySelector('.co-restore-stage img')`, 'sketch drawn in my hand')
  assert.equal(state.generated, 1)
  await shot('hw-3-order.png', '.co-sub[aria-labelledby="co-t2"]')
  // back to a template: an OT-3 order again, the cards come back
  await evaluate(`document.querySelector('.co-src-opt').click()`)
  await wait(`!document.querySelector('#co-src-h')`, 'panel gone')
  for (let i = 0; i < 50 && state.order.order_type !== 'OT3_TEMPLATE'; i++) await sleep(100)
  assert.equal(state.order.order_type, 'OT3_TEMPLATE')

  // 5. Vietnamese and Japanese, desktop and phone: the writer and the list read in the language, no overflow.
  state.styles[0].status = 'DRAFT'
  for (const lang of ['vi', 'ja']) {
    await setLang(lang)
    for (const [w, h] of [[1440, 1100], [390, 900]]) {
      await command('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 500 })
      await command('Page.navigate', { url: `http://127.0.0.1:${port}/account/styles/5` })
      await wait(`document.querySelectorAll('.hw-box').length === 72`, `${lang} ${w} writer`)
      assert.notEqual(await text('.hw-tab'), 'Page 1', `${lang}: tabs translated`)
      await noOverflow(`${lang} ${w} writer`)
      await shot(`hw-4-${lang}-${w}.png`)
    }
  }

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: my handwriting (list, create, the writer: 72 boxes a page, a box written with a pen in the pad, Next, the page saved as millimetre strokes on close, box states, a photographed page listing its missing letters, Send; Create Order: my approved handwriting makes an OT-2 order with handwriting_style_id, preview draws the sketch, back to a template; vi/ja at 1440 and 390). All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
