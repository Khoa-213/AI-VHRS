// Real browser DOM test of the two sides of "real orders on the home page" (2026-12-08, `BE/docs/FE_API_GUIDE.md` 7o-2):
// 1. the customer's order page: the box "let the workshop show photos of this piece on the home page" under the product
//    photos, not ticked until the customer says yes, saved at once (`PUT /orders/{id}/showcase-consent`), and unticking
//    says how many posts left the home page; a refusal from the backend is shown;
// 2. the workshop's `/staff/showcase` (Staff and Manager): photos of consenting orders to post (`/workshop/showcase/candidates`,
//    `POST .../from-photo` with title, description, order and shown), the posts with hide / show / edit / delete, and the
//    backend's 409 when a post of a withdrawn order is shown again.
// In en / vi / ja, dark and light. Every API call is intercepted (no backend). Run `npm run build` first.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, mkdtemp, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { closeBrowserOnStop } from './close-browser-on-stop.mjs'

const harmless = (e) => /Invalid InterceptionId|CDP timeout: Fetch\./.test(String(e?.message))
process.on('unhandledRejection', (e) => { if (!harmless(e)) throw e })
process.on('uncaughtException', (e) => { if (harmless(e)) return; console.error(e); process.exit(1) })

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const edge = process.env.TECH_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
assert.ok(existsSync(edge), 'Set TECH_BROWSER_PATH to an installed Chromium/Edge executable')
assert.ok(existsSync(join(root, 'dist/index.html')), 'Run npm run build first')
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-showcase-browser-'))
const shots = process.env.SHOWCASE_SHOTS || scratch
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-12-06T09:00:00Z'
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const IMG = 'https://storage.example.test'

const order = {
  id: 88, code: 'VH-SC-1', order_type: 'OT3_TEMPLATE', order_status: 'COMPLETED', production_status: 'DONE',
  paper_type_id: null, pen_type_id: null, ink_color_id: null, workshop_suggest_materials: false, quantity: 1, char_count: null,
  estimated_price_min: null, estimated_price_max: null, customer_note: null, info_request_note: null, reject_reason: null, reject_note: null,
  total_amount: '100000', deposit_amount: '50000', deposit_pct: '50', eta: null, last_saved_at: now, submitted_at: now, created_at: now, inputs: [], warnings: [],
}
const state = {
  consent: null, consentFails: false,
  candidates: [
    { photo_id: 501, order_id: 88, order_code: 'VH-SC-1', order_type: 'OT3_TEMPLATE', kind: 'CLOSE_UP', url: `${IMG}/p501.png`, taken_at: now, consent_at: now, post_ids: [] },
    // the same order's whole-sheet photo and an older close-up: never a card of their own (one card per order, close-up only)
    { photo_id: 500, order_id: 88, order_code: 'VH-SC-1', order_type: 'OT3_TEMPLATE', kind: 'OVERALL', url: `${IMG}/p500.png`, taken_at: now, consent_at: now, post_ids: [] },
    { photo_id: 499, order_id: 88, order_code: 'VH-SC-1', order_type: 'OT3_TEMPLATE', kind: 'CLOSE_UP', url: `${IMG}/p499.png`, taken_at: now, consent_at: now, post_ids: [] },
    { photo_id: 502, order_id: 89, order_code: 'VH-SC-2', order_type: 'OT2_LEARNED_STYLE', kind: 'CLOSE_UP', url: `${IMG}/p502.png`, taken_at: now, consent_at: now, post_ids: [7] },
  ],
  posts: [
    { id: 7, image_url: `${IMG}/s7.webp`, image_path: 'showcase/7.webp', title: 'Thư tay gửi mẹ', description: 'Mực nâu trên giấy kraft.', order_type: 'OT2_LEARNED_STYLE', sort_order: 1, is_visible: true, posted_by: 3, created_at: now, updated_at: now, order_id: 89, source_photo_id: 502 },
    { id: 8, image_url: `${IMG}/s8.webp`, image_path: 'showcase/8.webp', title: 'Bài đơn đã rút', description: null, order_type: 'OT3_TEMPLATE', sort_order: 2, is_visible: false, posted_by: 3, created_at: now, updated_at: now, order_id: 90, source_photo_id: 600 },
  ],
}
const sent = []
let actor = 'CUSTOMER'
let nextPost = 20

const server = createServer(async (req, res) => {
  try {
    const path = new URL(req.url, 'http://localhost').pathname
    const target = path.startsWith('/assets/') ? join(root, 'dist', path) : join(root, 'dist/index.html')
    assert.ok(resolve(target).startsWith(resolve(root, 'dist')))
    res.setHeader('Content-Type', ({ '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml' })[extname(target)] || 'text/html')
    res.end(await readFile(target))
  } catch { res.statusCode = 404; res.end() }
})
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
const port = server.address().port
let browser, ws
const errors = []
const refusal = (code, message, status = 409) => [{ error: { code, message } }, status]

/** The fake backend: [body, status, mime]. */
function answer(method, host, path, body) {
  if (host === 'storage.example.test') return [PNG, 200, 'image/png']
  if (path === '/me') return [{ id: 17, email: 'test@example.test', full_name: 'Browser Test', role: actor, status: 'ACTIVE', addresses: [], created_at: now }]
  if (path.includes('notifications')) return [{ items: [], total: 0, unread_count: 0 }]
  if (path.includes('conversations')) return [path.endsWith('unread-count') ? { unread_count: 0 } : { items: [], total: 0 }]
  // customer
  if (path === '/orders/88' && method === 'GET') return [order]
  if (path === '/orders/88/product-photos') {
    return [{ order_status: 'COMPLETED', photos: [{ id: 501, kind: 'OVERALL', url: `${IMG}/p501.png` }], sketch_preview_url: null, acceptance_due_at: null,
      can_accept: false, can_request_rewrite: false, free_rewrite_used: false, showcase_consent: state.consent, showcase_consent_at: null }]
  }
  if (path === '/orders/88/showcase-consent' && method === 'PUT') {
    sent.push(`consent ${body.allow}`)
    if (state.consentFails) return refusal('SHOWCASE_CONSENT_NOT_AVAILABLE', 'Sản phẩm chưa có ảnh')
    const hidden = state.consent === true && body.allow === false ? [7] : []
    state.consent = body.allow
    return [{ order_id: 88, showcase_consent: body.allow, showcase_consent_at: now, hidden_post_ids: hidden }]
  }
  if (path.endsWith('/review')) return refusal('REVIEW_NOT_FOUND', 'No review', 404)
  if (path.endsWith('/quotation')) return [{ id: 1, version: 1, status: 'APPROVED', line_items: [], options: [], chosen_option: null, char_count: 10, quantity: 1, final_total: '100000', min_deposit_pct: '50', eta: null, valid_until: null, pdf_url: null, note: '', sketch: null }]
  if (path.endsWith('/payments') || path.endsWith('/refunds') || path.endsWith('/shipment')) return [[]]
  if (path.startsWith('/catalog/')) return [[]]
  // workshop
  if (path === '/workshop/showcase/candidates') return [{ items: state.candidates, next_before_id: null }]
  if (path === '/workshop/showcase' && method === 'GET') return [state.posts]
  if (path === '/workshop/showcase/from-photo' && method === 'POST') {
    sent.push(`post ${JSON.stringify(body)}`)
    const c = state.candidates.find((x) => x.photo_id === body.photo_id)
    const post = { id: nextPost++, image_url: `${IMG}/s.webp`, image_path: 'showcase/x.webp', title: body.title, description: body.description, order_type: c.order_type, sort_order: body.sort_order, is_visible: body.is_visible, posted_by: 3, created_at: now, updated_at: now, order_id: c.order_id, source_photo_id: c.photo_id }
    state.posts.push(post); c.post_ids.push(post.id)
    return [post, 201]
  }
  const one = /^\/workshop\/showcase\/(\d+)$/.exec(path)
  if (one) {
    const post = state.posts.find((p) => p.id === Number(one[1]))
    if (method === 'DELETE') { sent.push(`delete ${post.id}`); state.posts = state.posts.filter((p) => p !== post); return ['', 204, 'text/plain'] }
    sent.push(`patch ${post.id} ${JSON.stringify(body)}`)
    if (post.id === 8 && body.is_visible === true) return refusal('SHOWCASE_CONSENT_REQUIRED', 'Khách đã rút đồng ý')
    Object.assign(post, { title: body.title ?? post.title, description: 'description' in body ? body.description : post.description, is_visible: body.is_visible ?? post.is_visible, sort_order: body.sort_order ?? post.sort_order })
    return [post]
  }
  if (path.startsWith('/workshop/') || path.startsWith('/manager/')) return [{ items: [], total: 0, page: 1, page_size: 20 }]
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
    if (u.hostname.includes('fonts.')) return void fulfill(requestId, '', 404, 'text/plain')
    if (request.method === 'OPTIONS') return void fulfill(requestId, {})
    const path = u.pathname.replace('/api/v1', '')
    try {
      const [data, code = 200, mime = 'application/json'] = answer(request.method, u.hostname, path, request.postData ? JSON.parse(request.postData) : {})
      await fulfill(requestId, data, code, mime)
    } catch (e) { errors.push(e.message); await fulfill(requestId, { error: { code: 'TEST_ERROR', message: e.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  await command('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.setItem('aivhrs-auth',JSON.stringify({access:'test-only',refresh:'test-only'}));if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');` })
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.text + ' ' + (r.exceptionDetails.exception?.description ?? '')); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 150; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}\n${errors.join('\n')}\n${sent.slice(-6).join('\n')}\n${(await evaluate('document.body.innerText')).slice(0, 1500)}`) }
  const shot = async (name, selector) => {
    const clip = selector ? await evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.left + scrollX - 16, y: r.top + scrollY - 16, width: r.width + 32, height: r.height + 32, scale: 1 } })()`) : undefined
    const r = await command('Page.captureScreenshot', { format: 'png', ...(clip ? { clip, captureBeyondViewport: true } : {}) }); const f = join(shots, name); await writeFile(f, Buffer.from(r.data, 'base64')); console.log('Screenshot: ' + f)
  }
  const as = (role, lang, theme) => evaluate(`localStorage.setItem('aivhrs-user', JSON.stringify({id:17,name:'Browser Test',role:${JSON.stringify(role === 'CUSTOMER' ? 'customer' : 'staff')},apiRole:${JSON.stringify(role)}})); localStorage.setItem('aivhrs-lang', ${JSON.stringify(lang)}); localStorage.setItem('aivhrs-theme', ${JSON.stringify(theme)})`)
  const go = async (path) => { await command('Page.navigate', { url: `http://127.0.0.1:${port}${path}` }) }
  const text = (sel) => evaluate(`document.querySelector(${JSON.stringify(sel)})?.innerText ?? ''`)
  const btn = (label, scope = 'document') => `[...${scope}.querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(label)})`
  const press = async (label, scope) => { await wait(`!!(${btn(label, scope)}) && !(${btn(label, scope)}).disabled`, `button ${label}`); await evaluate(`(${btn(label, scope)}).click()`) }
  const noOverflow = async (label) => assert.equal(await evaluate('document.documentElement.scrollWidth > innerWidth + 1'), false, `sideways scroll: ${label}`)
  await command('Emulation.setDeviceMetricsOverride', { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false })
  await go('/')
  await wait(`!!document.querySelector('.lp-root')`, 'landing')

  // ---------- 1. customer ----------
  const COPY = {
    en: { label: 'Let the workshop show photos of this piece on the AI-VHRS home page', on: 'Saved. The workshop may show photos', off: '1 photo(s) of this piece were taken off the home page.' },
    vi: { label: 'Cho xưởng dùng ảnh sản phẩm này trên trang chủ AI-VHRS', on: 'Đã lưu. Xưởng có thể đưa ảnh', off: 'Đã lưu. 1 ảnh của sản phẩm này đã được gỡ khỏi trang chủ.' },
    ja: { label: 'この作品の写真を AI-VHRS のトップページに載せることを工房に許可する', on: '保存しました。工房はこの作品の写真', off: 'この作品の写真 1 枚をトップページから外しました。' },
  }
  for (const [lang, theme] of [['en', 'light'], ['vi', 'dark'], ['ja', 'light']]) {
    actor = 'CUSTOMER'; state.consent = null; state.consentFails = false
    await as('CUSTOMER', lang, theme)
    await go('/orders/88/review')
    await wait(`!!document.querySelector('.ov-showcase [role=checkbox]')`, `consent box (${lang})`)
    const C = COPY[lang]
    assert.ok((await text('.ov-showcase')).includes(C.label), await text('.ov-showcase'))
    assert.equal(await evaluate(`document.querySelector('.ov-showcase [role=checkbox]').getAttribute('aria-checked')`), 'false', 'not ticked until the customer says yes')
    await evaluate(`document.querySelector('.ov-showcase [role=checkbox]').click()`)
    await wait(`document.querySelector('.ov-showcase [role=checkbox]').getAttribute('aria-checked') === 'true' && !document.querySelector('.ov-showcase [role=checkbox]').disabled`, 'ticked')
    assert.ok((await text('.ov-showcase')).includes(C.on), await text('.ov-showcase'))
    await noOverflow(`customer ${lang}`)
    await shot(`showcase-customer-${lang}-${theme}.png`, '.ov-showcase')
    // unticking takes the posts off the home page and says so
    await evaluate(`document.querySelector('.ov-showcase [role=checkbox]').click()`)
    await wait(`document.querySelector('.ov-showcase [role=checkbox]').getAttribute('aria-checked') === 'false' && !document.querySelector('.ov-showcase [role=checkbox]').disabled`, 'unticked')
    assert.ok((await text('.ov-showcase')).includes(C.off), await text('.ov-showcase'))
  }
  assert.deepEqual(sent.filter((s) => s.startsWith('consent')), ['consent true', 'consent false', 'consent true', 'consent false', 'consent true', 'consent false'])
  // a refusal from the backend is shown, and the box stays as it was
  state.consent = null; state.consentFails = true
  await as('CUSTOMER', 'en', 'light')
  await go('/orders/88/review')
  await wait(`!!document.querySelector('.ov-showcase [role=checkbox]')`, 'consent box')
  await evaluate(`document.querySelector('.ov-showcase [role=checkbox]').click()`)
  await wait(`!!document.querySelector('.ov-showcase .lg-error')`, 'refusal shown')
  assert.ok((await text('.ov-showcase .lg-error')).includes('This piece has no photos yet'), await text('.ov-showcase .lg-error'))
  assert.equal(await evaluate(`document.querySelector('.ov-showcase [role=checkbox]').getAttribute('aria-checked')`), 'false')

  // ---------- 2. workshop ----------
  for (const [role, lang, theme] of [['STAFF', 'en', 'light'], ['MANAGER', 'vi', 'dark'], ['STAFF', 'ja', 'dark']]) {
    actor = role
    await as(role, lang, theme)
    await go('/staff/showcase')
    await wait(`document.querySelectorAll('.scm-card').length === 2`, `candidates (${role} ${lang})`)
    assert.ok(await evaluate(`!!document.querySelector('a[href="/staff/showcase"]')`), 'sidebar link')
    const cards = await text('.scm-grid')
    assert.ok(cards.includes('VH-SC-1') && cards.includes('VH-SC-2'), cards)
    assert.ok(!/scm\.|ot\.OT/.test(await evaluate('document.body.innerText')), 'no raw key')
    await noOverflow(`workshop ${role} ${lang}`)
    await shot(`showcase-staff-photos-${role}-${lang}-${theme}.png`)
  }

  // post a photo (English, Staff)
  actor = 'STAFF'
  await as('STAFF', 'en', 'light')
  await go('/staff/showcase')
  await wait(`document.querySelectorAll('.scm-card').length === 2`, 'candidates')
  assert.equal(await evaluate(`[...document.querySelectorAll('.scm-card')].filter(c => c.innerText.includes('VH-SC-1')).length`), 1, 'one card per order')
  assert.ok(!(await evaluate(`!!document.querySelector('.scm-card img[src$="p500.png"], .scm-card img[src$="p499.png"]')`)), 'only the newest close-up')
  await press('Post to the home page')
  await wait(`!!document.querySelector('dialog.scm-dialog[open] input')`, 'post form')
  assert.equal(await evaluate(`${btn('Post', "document.querySelector('dialog')")}.disabled`), true, 'a title is required')
  await evaluate(`(() => { const set = (el, v) => { Object.getOwnPropertyDescriptor(el.constructor.prototype, 'value').set.call(el, v); el.dispatchEvent(new Event('input', { bubbles: true })) }; const d = document.querySelector('dialog'); set(d.querySelector('input'), 'Thiệp cưới mực xanh'); set(d.querySelector('textarea'), 'Robot viết 120 thiệp.'); set(d.querySelector('input[type=number]'), '3') })()`)
  await shot('showcase-staff-post-form.png')
  await press('Post', "document.querySelector('dialog')")
  await wait(`!document.querySelector('dialog.scm-dialog') && !!document.querySelector('.scm-ok')`, 'posted')
  assert.ok((await text('.scm-ok')).includes('Posted. The photo is on the home page.'))
  const posted = sent.find((s) => s.startsWith('post '))
  assert.equal(posted, 'post {"photo_id":501,"title":"Thiệp cưới mực xanh","description":"Robot viết 120 thiệp.","is_visible":true,"sort_order":3}')
  await wait(`[...document.querySelectorAll('.scm-card')][0].innerText.includes('Posted')`, 'first photo marked posted')

  // posts: hide, show a withdrawn one (409), edit, delete
  await press('On the home page (2 of 3 shown)')
  await wait(`document.querySelectorAll('.scm-card').length === 3`, 'three posts')
  await shot('showcase-staff-posts.png')
  const card = (title) => `[...document.querySelectorAll('.scm-card')].find(c => c.innerText.includes(${JSON.stringify(title)}))`
  await press('Hide', card('Thư tay gửi mẹ'))
  await wait(`(${card('Thư tay gửi mẹ')}).classList.contains('off')`, 'hidden')
  assert.ok(sent.includes('patch 7 {"is_visible":false}'))
  await press('Show', card('Bài đơn đã rút'))
  await wait(`!!document.querySelector('.scm .lg-error')`, 'refusal')
  assert.ok((await text('.scm .lg-error')).includes('took the permission back'), await text('.scm .lg-error'))
  await press('Edit', card('Thiệp cưới mực xanh'))
  await wait(`!!document.querySelector('dialog.scm-dialog[open] input')`, 'edit form')
  await evaluate(`(() => { const el = document.querySelector('dialog input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, 'Thiệp cưới Thu & Khang'); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  await press('Save', "document.querySelector('dialog')")
  await wait(`!document.querySelector('dialog.scm-dialog') && !!(${card('Thiệp cưới Thu & Khang')})`, 'edited')
  await evaluate(`window.confirm = () => true`)
  await press('Delete', card('Thiệp cưới Thu & Khang'))
  await wait(`document.querySelectorAll('.scm-card').length === 2`, 'deleted')
  assert.ok(sent.some((s) => /^delete 2\d$/.test(s)), sent.join('\n'))

  // nothing to post yet: the empty state says how a photo gets here
  state.candidates = []
  await go('/staff/showcase')
  await wait(`!!document.querySelector('.scm-empty')`, 'empty')
  assert.ok((await text('.scm-empty')).includes('the customer ticks the home page box'))

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: real orders on the home page (customer box: not ticked by default, saved on each click, unticking reports the posts taken down, refusal shown; workshop: candidates for Staff and Manager, post with title / description / order, hide, 409 on showing a withdrawn order, edit, delete, empty state; en/vi/ja, dark and light). All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
