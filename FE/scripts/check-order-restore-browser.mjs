// Real Edge DOM test of the restored preview in Create Order's upload mode, with every API call intercepted (no backend, no data).
// Covers: the panel appears once a photo is uploaded, "Preview restoration" calls POST /orders/{id}/sketch/generate with
// discard_edits and shows the restored sketch under the photos (the right-hand box keeps the original photo), the engine's notes,
// "Restore again" and the stale notice after a rotation, the PDF case (button off), an engine error, a reload that reads the
// saved restoration back, the materials step (the right-hand box shows the restoration in the chosen paper, pen and ink and asks
// for the picture again when they change, as the text mode does), and the three languages at desktop and phone width. Run `npm run build` first.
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
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-order-restore-browser-'))
const shots = process.env.RESTORE_SHOTS || scratch
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-11-26T00:00:00Z'
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
// The page reads the first bytes of each picked file the way the server does (prepareUpload in services/orders.ts) and
// refuses anything that is not a real JPEG, PNG or PDF, so every file handed to the uploader is a real one of its type.
const SAMPLE = {
  'image/jpeg': '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/wAALCAABAAEBAREA/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/APQK/9k=',
  'image/png': PNG.toString('base64'),
  'application/pdf': Buffer.from("%PDF-1.4\n1 0 obj <</Type/Catalog/Pages 2 0 R>> endobj\n2 0 obj <</Type/Pages/Kids[3 0 R]/Count 1>> endobj\n3 0 obj <</Type/Page/Parent 2 0 R/MediaBox[0 0 10 10]>> endobj\ntrailer <</Root 1 0 R>>\n%%EOF\n").toString('base64'),
}
const fileFor = (name, mime) => { assert.ok(SAMPLE[mime], 'no sample file for ' + mime); return `new File([Uint8Array.from(atob(${JSON.stringify(SAMPLE[mime])}), (c) => c.charCodeAt(0))], ${JSON.stringify(name)}, { type: ${JSON.stringify(mime)} })` }
const NOTE = 'PAPER_EDGE_UNSURE'    // the engine sends codes; the page words them in the language in use

const state = { order: null, sketch: null, inputs: [], nextInput: 1, generate: [], failGenerate: false, notes: [NOTE, 'AI_WORDS_MISSING', 'UNCERTAIN_REGIONS'], previews: 0, blockNext: false, consents: [], aiNext: null,
  restored: [{ by: 'SYSTEM', ai: 'FAILED' }] }
const log = []
const newOrder = () => ({
  id: 88, code: 'VH-RS-1', order_type: 'OT1_COPY_RESTORE', order_status: 'DRAFT', production_status: 'NOT_STARTED',
  paper_type_id: null, pen_type_id: null, ink_color_id: null, workshop_suggest_materials: false, quantity: 1, char_count: null,
  estimated_price_min: null, estimated_price_max: null, customer_note: null, info_request_note: null, reject_reason: null, reject_note: null,
  eta: null, last_saved_at: now, submitted_at: null, created_at: now, inputs: [], warnings: [],
})
const photo = (id, mime) => ({
  id, kind: 'ORIGINAL_IMAGE', sort_order: id, mime_type: mime, file_size_bytes: 1000, quality_result: null, is_quality_warning: false,
  rotation_deg: 0, crop_box: null, text_content: null, template_id: null, font_size_mm: null, alignment: null, canvas_data: null,
})
const orderOut = () => ({ ...state.order, inputs: state.inputs })
const sketchOut = (warnings = []) => ({
  revision: { id: state.sketch.rev, seq: state.sketch.rev, parent_id: null, author: 'ENGINE', note: null, created_at: now },
  is_current: true, can_undo: false, can_redo: false, inputs_changed: state.sketch.changed, limits: {}, warnings,
  restored: state.restored,
  document: { pages: [{ no: 1, width_mm: 210, height_mm: 297, strokes: [{ id: 's1', kind: 'base', points: [[20, 30], [60, 32]] }], words: [], lines: [], paragraphs: [] }] },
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
function answer(method, host, path, postData) {
  const body = postData ? JSON.parse(postData) : {}
  if (host === 'storage.test') return ['', 200, 'text/plain']                       // the signed PUT of the photo itself
  if (path === '/me') return [{ id: 17, email: 'test@example.test', full_name: 'Browser Test', role: 'CUSTOMER', status: 'ACTIVE', addresses: [], created_at: now }]
  if (path === '/studio/assistant/status') return [{ enabled: false, available: false, providers: [], messages_left_today: 0, daily_message_limit: 30, sends_photos: false }]
  if (path === '/catalog/papers') return [[{ id: 1, code: 'P1', name: 'Paper A5', gsm: 100, surface: 'SMOOTH', size: 'A5', unit_price: '1000' }]]
  if (path === '/catalog/pens') return [[{ id: 1, code: 'G1', name: 'Gel pen', category: 'GEL', stroke_width_mm: '0.5', surcharge: '0' }]]
  if (path === '/catalog/pens/1/inks') return [[{ id: 1, pen_type_id: 1, name: 'Black ink', hex_code: '#111111', unit_price: '0' }]]
  if (path === '/catalog/templates' || path.startsWith('/catalog/pens')) return [[]]
  if (path === '/pricing/estimate') return [{ chars_min: 0, chars_max: 0, ...(state.sketch ? { price_min: '21000', price_max: '26000' } : { price_min: '10000', price_max: '12000' }), min_deposit_pct: '50', basis: 'IMAGE_ESTIMATE', materials_priced: false }]
  if (path.includes('notifications')) return [{ items: [], total: 0, unread_count: 0 }]
  if (path.includes('conversations')) return [path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }]
  if (path === '/orders' && method === 'POST') { state.order = newOrder(); return [orderOut(), 201] }
  if (path === '/orders') return [{ items: state.order ? [orderOut()] : [], total: state.order ? 1 : 0, page: 1, page_size: 20 }]
  if (path === '/orders/88' && method === 'GET') return [orderOut()]
  if (path === '/orders/88' && method === 'PATCH') { Object.assign(state.order, body); return [orderOut()] }
  if (path === '/orders/ai-photo-check/info') return [{ enabled: true, available: true, providers: ['gemini'], consent_text: 'Ảnh sẽ được gửi tới Google (Gemini).' }]
  if (path === '/orders/88/inputs/upload-url') {
    const p = photo(state.nextInput++, body.mime_type)
    state.inputs.push(p)
    return [{ input_id: p.id, upload_url: `https://storage.test/up/${p.id}`, method: 'PUT' }, 201]
  }
  const confirm = /^\/orders\/88\/inputs\/(\d+)\/confirm$/.exec(path)
  if (confirm) {
    const p = state.inputs.find((i) => i.id === Number(confirm[1]))
    state.consents.push(body.ai_consent === true)
    p.quality_result = state.blockNext ? { analysed: true, issues: ['BLURRY'], blocking: ['TOO_BLURRY'] } : { ok: true, blocking: [] }
    if (state.aiNext) p.quality_result = { ...p.quality_result, ...state.aiNext }
    p.is_quality_warning = state.blockNext || (state.aiNext?.ai_blocking?.length ?? 0) > 0
    state.aiNext = null
    state.blockNext = false
    if (state.sketch) state.sketch.changed = true
    return [p]
  }
  const one = /^\/orders\/88\/inputs\/(\d+)$/.exec(path)
  if (one && method === 'PATCH') {
    const p = state.inputs.find((i) => i.id === Number(one[1]))
    Object.assign(p, body)
    if (state.sketch) state.sketch.changed = true
    return [p]
  }
  if (one && method === 'DELETE') { state.inputs = state.inputs.filter((i) => i.id !== Number(one[1])); if (state.sketch) state.sketch.changed = true; return ['', 204] }
  if (/^\/orders\/88\/inputs\/\d+\/file$/.test(path)) return [{ url: 'https://storage.test/photo.png' }]
  if (path === '/photo.png') return [PNG, 200, 'image/png']
  if (path === '/orders/88/sketch/generate') {
    state.generate.push(body)
    if (state.inputs.some((i) => i.mime_type === 'application/pdf')) return [{ error: { code: 'PDF_NOT_SUPPORTED_AI', message: 'PDF' } }, 422]
    if (state.failGenerate) return [{ error: { code: 'STORAGE_UNAVAILABLE', message: 'Kho lưu trữ đang lỗi.' } }, 503]
    state.sketch = { rev: (state.sketch?.rev ?? 40) + 1, changed: false }
    state.order.last_saved_at = new Date(Date.parse(now) + state.generate.length * 1000).toISOString()   // the restoration prices the order again
    return [sketchOut(state.notes), 201]
  }
  if (path === '/orders/88/sketch' && method === 'GET') return state.sketch ? [sketchOut()] : [{ error: { code: 'SKETCH_NOT_GENERATED', message: 'No sketch' } }, 404]
  if (path === '/orders/88/sketch/preview') { state.previews++; return [PNG, 200, 'image/png'] }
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
      const [data, code = 200, mime = 'application/json'] = answer(request.method, u.hostname, path, request.method === 'PUT' && u.hostname === 'storage.test' ? null : request.postData)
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
  const upload = (name, mime) => evaluate(`(() => { const input = document.querySelector('.co-drop input[type=file]'); const dt = new DataTransfer(); dt.items.add(${fileFor(name, mime)}); input.files = dt.files; input.dispatchEvent(new Event('change', { bubbles: true })) })()`)
  // A saved draft with content opens on the materials step: go back to the first one.
  const firstStep = async () => { await wait(`!!document.querySelector('.co-step')`, 'steps'); await evaluate(`document.querySelector('.co-step').click()`); await sleep(150) }
  const setLang = async (lang) => { await evaluate(`localStorage.setItem('aivhrs-lang', ${JSON.stringify(lang)})`) }

  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })

  // 1. Upload mode, no photo yet: no restoration panel.
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/create-order#mode=upload` })
  await wait(`!!document.querySelector('.co-drop')`, 'upload mode')
  assert.equal(await evaluate(`!!document.querySelector('.co-restore')`), false, 'no panel before a photo')

  // 2-3. One JPG: the restoration is drawn by itself once the photo is in (owner 2026-12-01: the customer sees it in the
  // chosen materials and the workshop gets it as version 1), with discard_edits, under the photos; nothing is clicked.
  await upload('letter.jpg', 'image/jpeg')
  await wait(`!!document.querySelector('.co-restore')`, 'restore panel')
  // 2026-12-20: the bar and the label name who is at it; this photo never went to the AI, so neither says "AI"
  await wait(`!!document.querySelector('.co-restore .co-progress') && !!document.querySelector('.co-made--busy')`, 'working at once, before the request')
  assert.equal((await text('.co-made--busy')).trim(), 'Restoring, by the system')
  assert.ok(!/AI/.test(await text('.co-restore .co-progress')), 'no AI step for a photo the AI did not see')
  // 2026-12-21: one step at a time. While the restoration is drawn the drop zone and the photo's tools are off and say why
  const LOCK = 'The system is restoring your photo. Wait for it to finish.'
  assert.equal(await evaluate(`document.querySelector('.co-drop')?.title`), LOCK, 'drop zone says why it is off')
  assert.equal(await evaluate(`document.querySelector('.co-drop input.co-file').disabled`), true, 'no upload on top of the restoration')
  assert.equal(await evaluate(`document.querySelector('.co-photo')?.title`), LOCK, 'photo tools say why they are off')
  assert.equal(await evaluate(`[...document.querySelectorAll('.co-photo button, .co-photo input[type=range]')].every((b) => b.disabled)`), true, 'remove, rotate and crop are off')
  assert.equal(await evaluate(`[...document.querySelectorAll('.co-pick--stack button, .co-seg--how button')].every((b) => b.disabled)`), true, 'input modes and the assistant switch are off')
  assert.equal(await evaluate(`document.querySelector('.co-next').disabled`), true, 'Next waits for the restoration')
  assert.ok((await text('.co-need')).includes(LOCK), 'the hint beside Next says why')
  await shot('restore-1-before.png')
  await wait(`!!document.querySelector('.co-restore .oa-view img.oa-view-img')`, 'restoration drawn by itself')
  assert.equal(state.generate.length, 1, 'drawn once, by itself')
  await wait(`/26[.,]000/.test(document.querySelector('.co-rail').textContent)`, 'the price range follows the restoration (2026-12-22)')
  await wait(`!document.querySelector('.co-drop.is-locked') && !document.querySelector('.co-photo.is-locked')`, 'tools back when the restoration ends')
  assert.equal(await evaluate(`document.querySelector('.co-drop input.co-file').disabled`), false)
  assert.equal(await evaluate(`[...document.querySelectorAll('.co-pick--stack button')].some((b) => !b.disabled)`), true, 'input modes are on again')
  assert.equal(await evaluate(`[...document.querySelectorAll('.co-photo-head button, .co-photo-rot:first-child button')].every((b) => !b.disabled)`), true, 'remove and rotate are on again')
  assert.deepEqual(state.generate.at(-1), { discard_edits: true })
  assert.ok((await text('.co-restore-notes')).includes('The edge of the paper was hard to find'), 'engine note worded')
  assert.ok(!(await text('.co-restore-notes')).includes(NOTE), 'never the raw code')
  // 2026-12-19: the AI's reading has words the restoration lost: a sentence, never the code
  assert.ok((await text('.co-restore-notes')).includes('The AI read words on your photo'), 'AI_WORDS_MISSING is worded')
  assert.ok(!(await text('.co-restore-notes')).includes('AI_WORDS_MISSING'), 'the code is not shown')
  assert.ok(!(await text('.co-restore-notes')).includes('UNCERTAIN_REGIONS'), 'the Staff reminder is not shown to the customer')
  // 2026-12-20: between the photos and the restoration, how it was restored; the AI gave nothing = said, order goes on
  assert.ok((await text('.co-made')).includes('Restored by the system'), 'restored by the system')
  assert.ok((await text('.co-made')).includes('AI did not answer'), 'says the AI did not answer')
  assert.ok((await text('.co-made')).length < 60, 'labels only, no sentence')
  assert.ok(!/gemini|google|model/i.test(await text('.co-made')), 'never a provider or a model')
  assert.equal(await evaluate(`document.querySelector('.co-made-list').nextElementSibling?.classList.contains('co-restore')`), true, 'right above the restoration')
  assert.equal((await text('.co-restore-head button')).trim(), 'Restore again')
  assert.equal(await evaluate(`!!document.querySelector('.co-rail .co-preview .oa-view')`), false, 'right box keeps the original, not the sketch')
  assert.equal(await evaluate(`!!document.querySelector('.co-restore .oa-stale')`), false, 'fresh restoration is not stale')
  await noOverflow('restored 1440'); await shot('restore-2a-how.png', '.co-made-list'); await shot('restore-2-restored.png', '.co-restore')

  // 4. Rotating a photo makes the restoration stale until it is drawn again.
  await evaluate(`[...document.querySelectorAll('.co-file-row button, .co-photo button')].find(b => /rotat/i.test(b.getAttribute('aria-label') || b.title || b.textContent))?.click()`)
  await wait(`!!document.querySelector('.co-restore .oa-stale')`, 'stale notice after rotation')
  state.restored = [{ by: 'SYSTEM_AI', ai: 'PICTURE' }]
  await evaluate(`${restoreBtn}.click()`)
  await wait(`!document.querySelector('.co-restore .oa-stale') && document.querySelector('.co-restore-head button').textContent.trim() === 'Restore again'`, 'fresh again')
  assert.ok((await text('.co-made')).includes('Restored by the system + AI'), 'restored with the AI')
  await shot('restore-2b-how.png', '.co-made-list')
  assert.equal(state.generate.length, 2)
  await sleep(1200)
  assert.equal(state.generate.length, 2, 'a restoration is not drawn again by itself once there is one')

  // 4b. How to restore (2026-12-23): faithful until the customer says otherwise; another choice is saved and drawn again by itself.
  const picked = () => evaluate(`[...document.querySelectorAll('.co-mode [role=radio]')].map((b) => b.getAttribute('aria-checked')).join()`)
  assert.equal(await picked(), 'true,false', 'faithful by default')
  assert.equal(state.order.restoration_mode, undefined, 'the default is not sent')
  state.sketch.changed = true
  await evaluate(`document.querySelectorAll('.co-mode [role=radio]')[1].click()`)
  for (let i = 0; i < 80 && state.generate.length < 3; i++) await sleep(100)
  assert.equal(state.order.restoration_mode, 'ASSISTED', 'choice saved')
  assert.equal(state.generate.length, 3, 'drawn again for the new choice')
  await wait(`!document.querySelector('.co-drop.is-locked')`, 'redrawn')
  assert.equal(await picked(), 'false,true')
  assert.equal(await evaluate(`[...document.querySelectorAll('.co-mode .co-opt-sub')].every((e) => e.scrollHeight <= e.clientHeight + 1)`), true, 'what the customer agrees to is not cut')
  await shot('restore-2c-mode.png', '.co-mode')
  state.generate.pop()                       // the counts below are about the photos

  // 5. A reload reads the saved restoration back (GET /sketch), without the notes of the drawing.
  assert.equal(await evaluate('location.pathname'), '/create-order/draft/88')
  await command('Page.reload')
  await firstStep()
  await wait(`!!document.querySelector('.co-restore .oa-view img.oa-view-img')`, 'restoration after reload')
  assert.equal(await evaluate(`!!document.querySelector('.co-restore-notes')`), false, 'notes only for a drawing just made')
  assert.equal(state.generate.length, 2, 'a reload does not draw again')

  // 5b. Materials step: the right-hand box shows the restoration, not the original photo,
  // and picking a paper (then the only pen and ink) saves it and asks for the picture again, as in the text mode.
  await evaluate(`document.querySelectorAll('.co-step')[1].click()`)
  await wait(`!!document.querySelector('.co-rail .co-preview .oa-view img.oa-view-img')`, 'restoration in the right-hand box at the materials step')
  // (The close-up of the writing is drawn only from a picture with a line of writing; the 1 px test picture has none.)
  const shown = state.previews
  await wait(`!!document.querySelector('.co-ptile')`, 'paper choices')
  await evaluate(`document.querySelector('.co-ptile').click()`)
  for (let i = 0; i < 60 && !(state.order.paper_type_id === 1 && state.previews > shown); i++) await sleep(100)
  assert.equal(state.order.paper_type_id, 1, 'paper saved')
  assert.ok(state.previews > shown, 'the sketch picture is asked for again in the new paper')
  assert.equal(state.generate.length, 2, 'a change of materials does not run the restoration again')
  await shot('restore-2b-materials.png', '.co-rail')
  await firstStep()
  assert.equal(await evaluate(`!!document.querySelector('.co-rail .co-preview .oa-view')`), false, 'first step: the right box keeps the original')

  // 5c. Photo gate: a photo the backend refuses (quality_result.blocking) says why in a red block, holds the order at the
  // first step and turns "Restore" off; removing it lets the order go on.
  await firstStep()
  state.blockNext = true
  await upload('blurred.jpg', 'image/jpeg')
  await wait(`!!document.querySelector('.co-quality--block')`, 'refused photo block')
  assert.match(await text('.co-quality--block'), /cannot be used/i)
  assert.equal(await evaluate(`document.querySelector('.co-next').disabled`), true, 'Continue is off with a refused photo')
  assert.equal(await evaluate(`${restoreBtn}.disabled`), true, 'no restoration from a refused photo')
  assert.ok((await text('.co-restore')).includes('cannot be used'), 'the restore panel says why')
  await shot('restore-2c-refused.png', '.co-photo:last-of-type')
  // 2026-12-20: a restoration belongs to its photos. With a photo removed the old picture and its label go at once and
  // the restoration is drawn again from the photos that are left, never shown under the old one.
  const drawnBefore = state.generate.length
  state.restored = [{ by: 'SYSTEM', ai: 'NONE' }]
  await evaluate(`[...document.querySelectorAll('.co-photo')].at(-1).querySelector('.co-photo-head button').click()`)
  await wait(`!document.querySelector('.co-quality--block')`, 'refused photo removed')
  for (let i = 0; i < 80 && state.generate.length === drawnBefore; i++) await sleep(100)
  assert.equal(state.generate.length, drawnBefore + 1, 'drawn again by itself from the photos that are left')
  await wait(`!!document.querySelector('.co-restore .oa-view img.oa-view-img') && !document.querySelector('.co-made--busy')`, 'the new restoration')
  assert.equal((await text('.co-made')).trim(), 'Restored by the system', 'the label is the new restoration\'s')
  assert.equal(await evaluate(`document.querySelector('.co-next').disabled`), false, 'Continue is on again')

  // 5d. AI check of photos (owner 2026-12-03): no photo went to the AI before the box above the upload area was ticked;
  // ticked, the confirm carries ai_consent, the AI's notes show as sentences, and a photo the system AND the AI both found
  // too dark is refused with the "take another photo" sentence.
  assert.ok(state.consents.length > 0 && state.consents.every((c) => c === false), 'nothing sent to the AI before the box is ticked')
  await wait(`!!document.querySelector('.co-ai-consent input[type=checkbox]')`, 'AI consent box')
  assert.ok((await text('.co-ai-consent')).includes('Google (Gemini)'), 'the box says who gets the photo')
  assert.ok(!/[ăâđêôơư]/i.test(await text('.co-ai-consent')), 'the English page has no Vietnamese in the consent sentence')
  assert.ok((await text('.co-ai-consent-tag')).includes('Recommended'), 'tagged as recommended')
  await shot('restore-5d-consent.png', '.co-ai-consent')
  await evaluate(`document.querySelector('.co-ai-consent input[type=checkbox]').click()`)
  // the backend's issue_texts are Vietnamese; the page words the codes in the language in use (English here)
  const aiNote = 'Glare or a reflection hides part of the writing.'
  state.aiNext = { ai_consent: true, ai: { status: 'CHECKED', issues: ['GLARE'], issue_texts: ['Ảnh bị lóa hoặc phản chiếu ánh sáng, che mất một phần nét chữ.'] }, ai_blocking: [] }
  await upload('glare.jpg', 'image/jpeg')
  await wait(`document.body.innerText.includes(${JSON.stringify(aiNote)})`, 'AI note shown')
  assert.equal(state.consents.at(-1), true, 'the confirm carries ai_consent once the box is ticked')
  assert.ok((await text('.co-photo:last-of-type')).includes('The AI noticed'), 'AI notes titled')
  await evaluate(`[...document.querySelectorAll('.co-photo')].at(-1).querySelector('.co-photo-head button').click()`)
  await wait(`!document.body.innerText.includes(${JSON.stringify(aiNote)})`, 'AI-noted photo removed')
  state.aiNext = { ai_consent: true, issues: ['TOO_DARK'], ai: { status: 'CHECKED', issues: ['TOO_DARK'], issue_texts: ['Ảnh thiếu sáng, khó nhìn nét chữ.'] },
                   ai_blocking: ['TOO_DARK'], blocking: ['TOO_DARK'] }
  await upload('dark.jpg', 'image/jpeg')
  await wait(`!!document.querySelector('.co-quality--block')`, 'agreed refusal block')
  const block = await text('.co-quality--block')
  assert.match(block, /too dark/i, 'the reason in words')
  assert.match(block, /cannot be used for the restoration/i, 'asks for another photo')
  assert.equal(await evaluate(`document.querySelector('.co-next').disabled`), true, 'Continue is off with a refused photo')
  await shot('restore-2d-ai-refused.png', '.co-photo:last-of-type')
  await evaluate(`[...document.querySelectorAll('.co-photo')].at(-1).querySelector('.co-photo-head button').click()`)
  await wait(`!document.querySelector('.co-quality--block')`, 'agreed refusal removed')
  await evaluate(`document.querySelector('.co-ai-consent input[type=checkbox]').click()`)

  // 6. An engine failure shows the error and keeps the button.
  state.failGenerate = true
  await evaluate(`${restoreBtn}.click()`)
  await wait(`!!document.querySelector('.lg-error')`, 'engine error shown')
  assert.equal(await evaluate(`${restoreBtn}.disabled`), false, 'can try again')
  state.failGenerate = false

  // 7. A PDF among the photos: the button is off and the PDF note says why; the server is not asked.
  const before = state.generate.length
  await upload('scan.pdf', 'application/pdf')
  await wait(`${restoreBtn}.disabled && document.querySelector('.co-restore').innerText.includes('PDF')`, 'PDF disables restore')
  assert.equal(state.generate.length, before)

  // 8. Vietnamese and Japanese, desktop and phone width.
  for (const lang of ['vi', 'ja']) {
    await setLang(lang)
    for (const [w, h] of [[1440, 1100], [390, 900]]) {
      await command('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 500 })
      await command('Page.reload')
      await firstStep()
      await wait(`!!document.querySelector('.co-restore-title')`, `${lang} ${w}`)
      const title = await text('.co-restore-title')
      assert.notEqual(title.trim(), 'Restored preview', `${lang}: title translated`)
      await noOverflow(`${lang} ${w}`)
      await evaluate(`document.querySelector('.co-restore').scrollIntoView({ block: 'center' })`)
      await shot(`restore-3-${lang}-${w}.png`, '.co-restore')
    }
  }

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: upload-mode restoration (panel after upload, restoration drawn by itself with discard_edits, sketch under the photos, original kept on the right at step 1, restoration in the chosen materials at the materials step, a refused photo holds the order, the AI check box (no photo to the AI before it is ticked, its notes, a refusal both checks agreed on), engine notes, stale after rotation, restore again, reload reads it back, engine error, PDF disables it, vi/ja at 1440 and 390). All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
