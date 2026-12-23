// Real Edge DOM test of the AI assistant on a restoration order (OT-1) in Create Order, with every API call intercepted (no
// backend, no model, no data). Owner request 2026-11-29: the customer hands the photo to the assistant in its own panel and
// edits the restored strokes by talking to it; without the assistant the upload flow is unchanged
// (check-order-restore-browser.mjs).
// Covers: the assistant stays in upload mode, the "works from" choice, a photo handed over with the picture button (uploaded
// as the order's photo, then a message is sent for the customer and the turn's proposal is applied), the restored sketch in
// the sketch box (no manual "Preview restoration" panel beside the assistant), a typed follow-up on that sketch, "By myself"
// bringing the manual panel back, a photo handed over from the text mode (the draft becomes a restoration order), and
// vi / ja at phone width. Run `npm run build` first.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, mkdtemp, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { closeBrowserOnStop } from './close-browser-on-stop.mjs'
import { aiPolicy } from './privacy-fixture.mjs'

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
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-order-ai-photo-browser-'))
const shots = process.env.AI_PHOTO_SHOTS || scratch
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
const NOTE = 'Ảnh hơi nghiêng; đã nắn lại trước khi dò nét.'

const state = { order: null, sketch: null, inputs: [], nextInput: 1, generate: [], failGenerate: false, notes: [NOTE] }
/** The assistant's side of the fake backend: it PROPOSES, the page applies the proposal at once. */
const ai = { consented: false, left: 30, msgs: [], proposals: {}, bodies: [], created: [], nextMsg: 1, session: null }
const sse = (events) => events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join('')
const message = (id, role, content, proposal = null) => ({ id, role, content, status: 'OK', provider: 'test', model: 'test', tool_calls: [], created_at: now, proposal })
const reset = () => { Object.assign(state, { order: null, sketch: null, inputs: [], nextInput: 1, generate: [] }); Object.assign(ai, { msgs: [], proposals: {}, bodies: [], created: [], nextMsg: 1, session: null }) }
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
  if (path === '/privacy-policy/ai-chat') return [aiPolicy({ providers: ['Anthropic (Claude)'] })]
  if (path === '/me/assistant/consent' && method === 'POST') { ai.consented = true; return [{ policy_version: 'AI-1.0', accepted: true, accepted_at: now }] }
  if (path === '/studio/assistant/status') return [{ enabled: true, available: true, providers: ['test'], messages_left_today: ai.left, daily_message_limit: 30, sends_photos: false }]
  if (path === '/orders/88/assistant/messages') {
    const msgs = ai.msgs.map((m) => ({ ...m, proposal: m.pid ? ai.proposals[m.pid] : null }))
    return [{ consented_at: ai.consented ? now : null, policy_version: 'AI-1.0', policy_accepted: ai.consented, session: ai.session ? { id: 1, title: null, title_is_custom: false, created_at: now, last_message_at: now } : null, flags: [], messages: msgs, proposals: Object.values(ai.proposals) }]
  }
  if (path === '/orders/88/assistant/sessions') return [[]]
  if (path === '/orders/88/assistant/messages/stream') {
    // The assistant never gets the picture: the message only says a photo was uploaded. The turn restores the order's photos
    // (as the backend does at the end of a turn) and answers with a proposal that carries the sketch.
    assert.ok(state.inputs.length > 0, 'the photo is on the order before the assistant is told about it')
    ai.bodies.push(body); ai.left -= 1; ai.session = 1
    const user = message(ai.nextMsg++, 'USER', body.text)
    const id = ai.nextMsg++
    const rev = (state.sketch?.rev ?? 40) + 1
    const pid = 30 + ai.bodies.length
    const proposal = { id: pid, message_id: id, parent_proposal_id: null, status: 'PENDING', applicable: true, blocked_reason: null, changes: [{ field: 'sketch', before: state.sketch?.rev ?? null, after: rev }],
      estimate: { price_min: 10000, price_max: 12000, currency: 'VND', is_estimate: true }, sketch_revision_id: rev, created_at: now, decided_at: null,
      preview: { revision_id: rev, pages: 1, preview_url: `/api/v1/orders/88/assistant/proposals/${pid}/preview`, sketch_changed: true, sketch_outdated: false } }
    ai.proposals[pid] = proposal
    const reply = message(id, 'ASSISTANT', ai.bodies.length === 1 ? 'Mình đã phục dựng nét chữ từ ảnh của bạn.' : 'Mình đã làm mượt các nét.', proposal)
    ai.msgs.push(user, { ...reply, pid })
    return [sse([['user_saved', { id: user.id }], ['provider', { provider: 'test', model: 'test' }], ['tool', { name: ai.bodies.length === 1 ? 'generate_sketch' : 'edit_strokes', ok: true, revision_id: rev }],
      ['proposal', { id: pid, sketch_revision_id: rev, fields: ['sketch'] }], ['reply', { user, reply, replayed: false, session_id: 1, sketch_revision_id: state.sketch?.rev ?? null, proposal }], ['done', {}]]), 200, 'text/event-stream']
  }
  const decide = /^\/orders\/88\/assistant\/proposals\/(\d+)\/apply$/.exec(path)
  if (decide) {
    const p = ai.proposals[Number(decide[1])]
    state.sketch = { rev: p.sketch_revision_id, changed: false }
    Object.assign(p, { status: 'APPLIED', applicable: false, blocked_reason: 'APPLIED' })
    return [{ proposal: p, current_sketch_revision_id: p.sketch_revision_id, estimate: p.estimate }]
  }
  if (/^\/orders\/88\/assistant\/proposals\/\d+\/preview$/.test(path)) return [PNG, 200, 'image/png']
  if (path === '/catalog/papers' || path === '/catalog/templates' || path.startsWith('/catalog/pens')) return [[]]
  if (path === '/pricing/estimate') return [{ chars_min: 0, chars_max: 0, price_min: '10000', price_max: '12000', min_deposit_pct: '50', basis: 'IMAGE_ESTIMATE', materials_priced: false }]
  if (path.includes('notifications')) return [{ items: [], total: 0, unread_count: 0 }]
  if (path.includes('conversations')) return [path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }]
  if (path === '/orders' && method === 'POST') { ai.created.push(body.order_type); state.order = { ...newOrder(), order_type: body.order_type }; return [orderOut(), 201] }
  if (path === '/orders') return [{ items: state.order ? [orderOut()] : [], total: state.order ? 1 : 0, page: 1, page_size: 20 }]
  if (path === '/orders/88' && method === 'GET') return [orderOut()]
  if (path === '/orders/88' && method === 'PATCH') { if (body.order_type) state.order.order_type = body.order_type; return [orderOut()] }
  if (path === '/orders/88/inputs/upload-url') {
    const p = photo(state.nextInput++, body.mime_type)
    state.inputs.push(p)
    return [{ input_id: p.id, upload_url: `https://storage.test/up/${p.id}`, method: 'PUT' }, 201]
  }
  const confirm = /^\/orders\/88\/inputs\/(\d+)\/confirm$/.exec(path)
  if (confirm) {
    const p = state.inputs.find((i) => i.id === Number(confirm[1]))
    // The backend's quality check: `state.warnNext` names what is wrong with the next photo (none = a good photo).
    p.quality_result = { analysed: true, issues: state.warnNext ?? [] }
    p.is_quality_warning = !!state.warnNext
    state.warnNext = null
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
    return [sketchOut(state.notes), 201]
  }
  if (path === '/orders/88/sketch' && method === 'GET') return state.sketch ? [sketchOut()] : [{ error: { code: 'SKETCH_NOT_GENERATED', message: 'No sketch' } }, 404]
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
  // Clicked only once the draft has moved on from step 1 and the step is free (it is locked while a restoration is loading or
  // drawn): on a slow machine an earlier click is lost and the page stays on the materials step.
  const firstStep = async () => {
    const dot = `document.querySelector('.co-step')`
    await wait(`!!${dot} && !${dot}.classList.contains('cur') && !${dot}.disabled`, 'the first step can be opened')
    await evaluate(`${dot}.click()`)
    await wait(`${dot}.classList.contains('cur')`, 'back on the first step')
  }
  const setLang = async (lang) => { await evaluate(`localStorage.setItem('aivhrs-lang', ${JSON.stringify(lang)})`) }

  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  const noOverflowAt = noOverflow
  /** "AI assistant", then the data policy dialog (asked on every visit): tick the box and the chat opens. */
  const enterAi = async () => {
    await wait(`!!document.querySelector('.co-how-ai') && !document.querySelector('.co-how-ai').disabled`, 'AI choice')
    await evaluate(`document.querySelector('.co-how-ai').click()`)
    await wait(`!!document.querySelector('.oap[open] .oap-agree input:not(:disabled)')`, 'policy dialog')
    await evaluate(`document.querySelector('.oap-agree input').click()`)
    await wait(`!document.querySelector('.oap') && !!document.querySelector('.oa')`, 'the chat opens after the tick')
  }
  /** Hands a file to the assistant with its picture button (the hidden file field of the composer). */
  const attach = (name, mime) => evaluate(`(() => { const input = document.querySelector('.oa-bar input[type=file]'); const dt = new DataTransfer(); dt.items.add(${fileFor(name, mime)}); input.files = dt.files; input.dispatchEvent(new Event('change', { bubbles: true })) })()`)
  const typeInto = (selector, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(el, ${JSON.stringify(value)}); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  const fromChoice = () => evaluate(`[...document.querySelectorAll('.co-tray--2[role=radiogroup]:not([aria-labelledby=co-mode-h]) button')].map(b => b.querySelector('.co-opt-name').textContent.trim() + ':' + b.getAttribute('aria-checked')).join('|')`)

  // 1. Upload mode, then "AI assistant": the assistant stays on photos (before, it always moved to the text mode).
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/create-order#mode=upload` })
  await wait(`!!document.querySelector('.co-drop')`, 'upload mode')
  await enterAi()
  assert.equal(await evaluate(`!!document.querySelector('.co-drop')`), true, 'the upload box stays beside the assistant')
  assert.equal(await fromChoice(), 'Your words:false|A photo of handwriting:true', 'the assistant works from photos here')
  assert.equal(await evaluate(`!!document.querySelector('.co-tray--3')`), false, 'the three manual modes are hidden while the assistant is picked')
  assert.ok((await text('.oa-list')).includes('Give me a photo or scan of handwriting'), 'the greeting is about photos')
  assert.ok((await text('.oa-list')).includes('I cannot see the picture itself'), 'and says what the assistant cannot do')
  assert.ok((await text('.oa-try')).includes('Upload a photo of handwriting'), 'the first suggestion is to upload a photo')
  assert.ok((await text('.co-sketch')).includes('The restored strokes appear here'), 'the sketch box says what will come')
  assert.equal(await evaluate(`document.querySelector('.oa-attach').disabled`), false, 'the picture button is on')
  await noOverflowAt('assistant on photos, empty, 1440'); await shot('ai-photo-1-empty.png')

  // 2. A photo handed to the assistant: it is uploaded as the order's photo, then a message is sent for the customer; the
  // turn's proposal (the restored sketch) is applied at once and shows in the sketch box.
  await attach('letter.jpg', 'image/jpeg')
  await wait(`!!document.querySelector('.co-sketch-stage .oa-view img.oa-view-img') && document.querySelectorAll('.oa-msg--bot').length >= 2 && !document.querySelector('.oa-composer.busy')`, 'restored sketch from the assistant')
  assert.deepEqual(ai.created, ['OT1_COPY_RESTORE'], 'the draft is a restoration order')
  assert.equal(ai.bodies.length, 1)
  assert.equal(ai.bodies[0].text, 'I just uploaded 1 photo. Please restore the strokes from it.')
  assert.equal(ai.bodies[0].from_order, true)
  assert.equal(JSON.stringify(ai.bodies[0]).includes('letter.jpg'), false, 'the message carries no file: the photo went to the order')
  const up = log.indexOf('POST /orders/88/inputs/upload-url'), said = log.indexOf('POST /orders/88/assistant/messages/stream')
  assert.ok(up >= 0 && said > up, 'uploaded first, then the assistant is told')
  assert.ok(log.includes('POST /orders/88/assistant/proposals/31/apply'), 'the page applies the proposal itself')
  assert.equal(await evaluate(`!!document.querySelector('.co-restore')`), false, 'no manual "Preview restoration" panel beside the assistant')
  assert.equal(state.generate.length, 0, 'the page did not call the engine itself: the restoration came with the turn')
  assert.ok((await text('.oa-chips')).includes('1 photo in the order'), 'the composer shows the photos of the order')
  assert.ok((await text('.oa-list')).includes('Mình đã phục dựng nét chữ từ ảnh của bạn.'))
  assert.equal(await evaluate(`document.querySelectorAll('.co-body [class*="co-photo"], .co-body .co-file-row').length > 0`), true, 'the photo is listed on the left, where it can be rotated, cropped or removed')
  assert.equal(await evaluate(`document.querySelector('.co-next').disabled`), false, 'the order can continue with the photo')
  await noOverflowAt('assistant on photos, restored, 1440'); await shot('ai-photo-2-restored.png')

  // 3. A typed follow-up works on that sketch: the message goes with its revision.
  await typeInto('.oa-input textarea', 'Smooth the shaky strokes')
  await evaluate(`document.querySelector('.oa-send').click()`)
  await wait(`document.querySelectorAll('.oa-msg--bot').length >= 3 && !document.querySelector('.oa-composer.busy')`, 'second answer')
  assert.equal(ai.bodies[1].text, 'Smooth the shaky strokes')
  assert.equal(ai.bodies[1].base_revision_id, 41, 'the follow-up names the sketch it was written on')
  assert.ok(log.includes('POST /orders/88/assistant/proposals/32/apply'))

  // 3b. A photo the quality check warns about: the customer is told what is wrong with it and what to do, on the photo and in
  // the chat, by the page itself (not left to the assistant's wording). The order can still go on.
  assert.equal(await evaluate(`!!document.querySelector('.co-quality') || !!document.querySelector('.oa-note--photo')`), false, 'no warning for a good photo')
  state.warnNext = ['BLURRY', 'LOW_CONTRAST']
  await attach('faded.jpg', 'image/jpeg')
  await wait(`document.querySelectorAll('.oa-msg--bot').length >= 4 && !document.querySelector('.oa-composer.busy') && !!document.querySelector('.co-quality')`, 'second photo restored, warning shown')
  const warn = await text('.co-quality')
  assert.ok(warn.includes('This photo may not be clear enough for a good restoration'), warn)
  assert.ok(warn.includes('The photo is blurry.') && warn.includes('The ink is faint against the paper.'), 'each reason comes with what to do')
  assert.ok(warn.includes('You can still send the order with this photo.'), 'the warning does not block the order')
  assert.equal(await evaluate(`document.querySelectorAll('.co-quality').length`), 1, 'only the photo with a problem is flagged')
  const chatWarn = await text('.oa-note--photo')
  assert.ok(chatWarn.includes('Photo 2 may not be clear enough: blurry, faint ink.'), chatWarn)
  assert.ok(chatWarn.includes('Take a clearer photo and replace it, or carry on with this one.'))
  assert.ok(await evaluate(`document.querySelector('.oa-note--photo').getBoundingClientRect().height < 90`), 'the warning in the chat is a short note, not a tall block')
  assert.equal(ai.bodies[2].text, 'I just uploaded 1 photo. Please restore the strokes from it.')
  assert.equal(await evaluate(`document.querySelector('.co-next').disabled`), false, 'a warning never blocks the next step')
  await noOverflowAt('quality warning, 1440'); await shot('ai-photo-2b-quality.png')

  // 4. "By myself": the manual flow is as before, with its own "Preview restoration" panel reading the same sketch.
  await evaluate(`[...document.querySelectorAll('.co-seg--how button')].find(b => b.textContent.trim() === 'By myself').click()`)
  await wait(`!document.querySelector('.oa') && !!document.querySelector('.co-restore') && !!document.querySelector('.co-tray--3')`, 'manual upload flow back')
  assert.equal((await text('.co-restore-head button')).trim(), 'Restore again')
  await wait(`!!document.querySelector('.co-restore .oa-view img.oa-view-img')`, 'the restoration made with the assistant shows in the manual panel')
  assert.ok((await text('.co-quality')).includes('The photo is blurry.'), 'the manual flow shows the same named warning on the photo')

  // 5. From the text mode: a photo handed to the assistant turns the draft into a restoration order.
  reset()
  log.length = 0
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/create-order` })
  await wait(`!!document.querySelector('.co-how-ai')`, 'create order, text mode')
  await enterAi()
  assert.equal(await fromChoice(), 'Your words:true|A photo of handwriting:false', 'the assistant starts on typed words')
  assert.equal(await evaluate(`!!document.querySelector('.co-drop')`), false)
  await attach('note.png', 'image/png')
  await wait(`!!document.querySelector('.co-sketch-stage .oa-view img.oa-view-img') && !document.querySelector('.oa-composer.busy')`, 'restored after a photo from the text mode')
  assert.deepEqual(ai.created, ['OT1_COPY_RESTORE'])
  assert.equal(await fromChoice(), 'Your words:false|A photo of handwriting:true', 'the form followed the photo')
  assert.equal(await evaluate(`!!document.querySelector('.co-drop')`), true)
  assert.equal(ai.bodies[0].text, 'I just uploaded 1 photo. Please restore the strokes from it.')

  // 6. Vietnamese and Japanese at phone width: no sideways scroll, no raw keys.
  for (const lang of ['vi', 'ja']) {
    await setLang(lang)
    await command('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
    await command('Page.navigate', { url: `http://127.0.0.1:${port}/create-order/draft/88` })
    await firstStep()                                   // a saved draft with a photo opens on the materials step
    await wait(`!!document.querySelector('.co-how-ai')`, `draft in ${lang}`)
    await enterAi()
    await wait(`!!document.querySelector('.oa-chips') && !!document.querySelector('.co-sketch-stage .oa-view')`, `assistant on the saved draft, ${lang}`)
    assert.equal(await evaluate(`/\b(oa|co)\.[a-zA-Z0-9.]+\b/.test(document.querySelector('.co').innerText)`), false, `raw key shown in ${lang}`)
    await noOverflowAt(`assistant on photos, ${lang} 390`); await shot(`ai-photo-3-${lang}-390.png`)
  }

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: assistant on a restoration order (stays in upload mode, works-from choice, named quality warning on the photo and in the chat, photo handed over with the picture button: uploaded then announced, proposal applied, restored sketch in the sketch box and no manual panel, typed follow-up on that revision, By myself brings the manual panel back, photo from the text mode turns the draft into a restoration order, vi/ja at 390). All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
