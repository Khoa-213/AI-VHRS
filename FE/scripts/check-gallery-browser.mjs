// Real browser DOM test of the landing page's gallery wall (2026-12-08): it shows only the workshop's showcase posts
// (`GET /catalog/showcase`, where a post made from a customer's order comes only while that customer allows it), never a
// sample drawn from the catalog, and it is left out when the backend has no post or does not answer. Every API call is
// intercepted (no backend). Covers: posts with their picture, title, description, order type and date in en / vi / ja,
// dark and light; a post with no picture or whose picture fails is left out; samples kept by an older version are removed;
// no catalog or preview call is made; an empty list and a server error hide the wall and keep the call to action.
// Run `npm run build` first.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, mkdtemp, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { deflateSync } from 'node:zlib'
import { closeBrowserOnStop } from './close-browser-on-stop.mjs'

const harmless = (e) => /Invalid InterceptionId|CDP timeout: Fetch\./.test(String(e?.message))
process.on('unhandledRejection', (e) => { if (!harmless(e)) throw e })
process.on('uncaughtException', (e) => { if (harmless(e)) return; console.error(e); process.exit(1) })

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const edge = process.env.TECH_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
assert.ok(existsSync(edge), 'Set TECH_BROWSER_PATH to an installed Chromium/Edge executable')
assert.ok(existsSync(join(root, 'dist/index.html')), 'Run npm run build first')
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-gallery-browser-'))
const shots = process.env.GALLERY_SHOTS || scratch
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

/** A portrait PNG of `w` x `h`: a cream sheet with dark lines, standing in for a photo of a written page. */
function png(w, h) {
  const crc = (buf) => { let c = ~0; for (const b of buf) { c ^= b; for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1)) } return ~c >>> 0 }
  const chunk = (type, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const td = Buffer.concat([Buffer.from(type), data]); const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([len, td, c]) }
  const raw = Buffer.alloc((w * 3 + 1) * h)
  for (let y = 0; y < h; y++) {
    raw[y * (w * 3 + 1)] = 0
    const line = y % 60 > 40 && y % 60 < 44
    for (let x = 0; x < w; x++) {
      const i = y * (w * 3 + 1) + 1 + x * 3
      const ink = line && x > 60 && x < w - 60
      raw[i] = ink ? 30 : 243; raw[i + 1] = ink ? 40 : 236; raw[i + 2] = ink ? 80 : 220
    }
  }
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))])
}
const PHOTO = png(600, 850)
/** The order's approved sketch (drawn by the backend from the robot's strokes): A-sheet proportions. */
const SKETCH = png(707, 1000)

const IMG = 'https://storage.example.test/showcase'
const POSTS = [
  { id: 11, image_url: `${IMG}/11.webp?sig=a`, sketch_url: 'https://storage.example.test/sketches/88/final.png?sig=s', title: 'Thiệp cưới Thu & Khang', description: 'Robot viết 120 thiệp bằng mực xanh.', order_type: 'OT3_TEMPLATE', sort_order: 0, created_at: '2026-12-05T08:00:00Z' },
  { id: 12, image_url: `${IMG}/12.webp?sig=b`, title: 'Thư tay gửi mẹ', description: null, order_type: 'OT2_LEARNED_STYLE', sort_order: 1, created_at: '2026-12-04T08:00:00Z' },
  { id: 13, image_url: null, title: 'Không có ảnh', description: null, order_type: null, sort_order: 2, created_at: '2026-12-03T08:00:00Z' },
  { id: 14, image_url: `${IMG}/14.webp?sig=c`, title: 'Ảnh hỏng', description: null, order_type: null, sort_order: 3, created_at: '2026-12-02T08:00:00Z' },
]
const state = { showcase: [200, POSTS] }
const log = []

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

/** The fake backend: [body, status, mime]. */
function answer(method, host, path) {
  if (host === 'storage.example.test') return path.endsWith('/14.webp') ? [{}, 404] : [path.startsWith('/sketches/') ? SKETCH : PHOTO, 200, 'image/png']
  if (path === '/catalog/showcase') return [state.showcase[1], state.showcase[0]]
  if (path.startsWith('/catalog/')) { errors.push(`the wall must not ask the catalog: ${method} ${path}`); return [[]] }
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
    // Fonts and anything else off the page's own API are not needed here.
    if (u.hostname.includes('fonts.')) return void fulfill(requestId, '', 404, 'text/plain')
    if (request.method === 'OPTIONS') return void fulfill(requestId, {})
    const path = u.pathname.replace('/api/v1', '')
    log.push(`${request.method} ${u.hostname}${path}`)
    try {
      const [data, code = 200, mime = 'application/json'] = answer(request.method, u.hostname, path)
      await fulfill(requestId, data, code, mime)
    } catch (e) { errors.push(e.message); await fulfill(requestId, { error: { code: 'TEST_ERROR', message: e.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  // A visitor, signed out, with the samples an older version kept in this browser.
  await command('Page.addScriptToEvaluateOnNewDocument', { source: `if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');localStorage.setItem('aivhrs-gallery-v2',JSON.stringify([{id:'sample-1',key:'/__gallery/x',title:'Tết greeting card'}]));` })
  // Reduced motion: a card opens the detail directly (no WebGL walk in a headless browser).
  await command('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] })
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 150; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}\n${errors.join('\n')}\n${log.slice(-12).join('\n')}`) }
  const shot = async (name, selector) => {
    const clip = selector ? await evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.left + scrollX, y: r.top + scrollY, width: r.width, height: r.height, scale: 1 } })()`) : undefined
    const r = await command('Page.captureScreenshot', { format: 'png', ...(clip ? { clip, captureBeyondViewport: true } : {}) })
    const f = join(shots, name); await writeFile(f, Buffer.from(r.data, 'base64')); console.log('Screenshot: ' + f)
  }
  const prefs = (lang, theme) => evaluate(`localStorage.setItem('aivhrs-lang', ${JSON.stringify(lang)}); localStorage.setItem('aivhrs-theme', ${JSON.stringify(theme)})`)
  const open = async () => {
    log.length = 0
    await command('Page.navigate', { url: `http://127.0.0.1:${port}/` })
    await wait(`!!document.querySelector('.lp-cta-card')`, 'call to action')
    await evaluate(`document.querySelector('#queue').scrollIntoView()`)
  }

  await command('Emulation.setDeviceMetricsOverride', { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false })
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/` })
  await wait(`!!document.querySelector('.lp-root')`, 'landing page')

  const LABELS = {
    en: { type: 'Order type', ot: 'Template writing', posted: 'Posted', note: 'What the customer sent, drawn on the order', zoom: 'See the real piece', back: 'Back to what the customer sent', date: '2026' },
    vi: { type: 'Loại đơn', ot: 'Viết theo mẫu', posted: 'Ngày đăng', note: 'Nội dung khách gửi, vẽ trên giấy', zoom: 'Xem bản thực tế', back: 'Xem lại bản khách gửi', date: '2026' },
    ja: { type: '注文の種類', ot: null, posted: '掲載日', note: 'お客様が送った内容を', zoom: '実物の写真を見る', back: 'お客様の原稿に戻る', date: '2026年12月5日' },
  }
  for (const [lang, theme] of [['en', 'dark'], ['vi', 'light'], ['ja', 'dark'], ['en', 'light']]) {
    await prefs(lang, theme)
    await open()
    // 1. Only the two posts whose picture arrived are on the wall, with the workshop's titles.
    await wait(`document.querySelectorAll('.gw-card:not([aria-hidden]) img').length === 2 && !document.querySelector('.gw-wait')`, `two pictures (${lang})`)
    const names = await evaluate(`[...document.querySelectorAll('.gw-card:not([aria-hidden])')].map(b => b.getAttribute('aria-label'))`)
    assert.equal(names.length, 2, `two pieces, not ${names}`)
    assert.ok(names[0].includes('Thiệp cưới Thu & Khang') && names[1].includes('Thư tay gửi mẹ'), names.join(' | '))
    const wall = await evaluate(`document.querySelector('.gw').innerText`)
    assert.ok(!/Không có ảnh|Ảnh hỏng|Tết greeting card|Wedding invitation/.test(wall), `no post without a picture, no sample: ${wall}`)
    assert.equal(await evaluate(`localStorage.getItem('aivhrs-gallery-v2')`), null, 'the old sample list is removed')
    assert.equal(await evaluate(`document.documentElement.getAttribute('data-theme')`), theme)
    assert.equal(await evaluate('document.documentElement.scrollWidth > innerWidth + 1'), false, 'no sideways scroll')
    await shot(`gallery-wall-${lang}-${theme}.png`, '.gw')

    // 2. The detail of the first piece: its facts from the post, translated.
    await evaluate(`document.querySelector('.gw-card:not([aria-hidden])').click()`)
    await wait(`!!document.querySelector('.gd .gd-card:not([aria-hidden]) .gd-title')`, `detail (${lang})`)
    await sleep(400)
    const card = await evaluate(`document.querySelector('.gd .gd-card:not([aria-hidden])').innerText`)
    const L = LABELS[lang]
    assert.ok(card.includes('Thiệp cưới Thu & Khang') && card.includes('Robot viết 120 thiệp bằng mực xanh.'), card)
    const low = card.toLowerCase()
    assert.ok(low.includes(L.type.toLowerCase()) && low.includes(L.posted.toLowerCase()) && card.includes(L.note) && card.includes(L.date) && /\b5\b|5日/.test(card), `${lang}: ${card}`)
    if (L.ot) assert.ok(low.includes(L.ot.toLowerCase()), `${lang}: ${card}`)
    assert.ok(!/lp\.gw\.|ot\.OT|Paper|Writing style/.test(card), `no raw key or sample fact: ${card}`)
    await shot(`gallery-detail-${lang}-${theme}.png`)

    // 3. The wall hangs what the customer sent; the QC photo (the real piece) is only asked for when it is opened.
    assert.ok(log.some((l) => l.includes('/sketches/88/final.png')), 'the sketch is hung')
    assert.ok(!log.some((l) => l.includes('/showcase/11.webp')), 'the QC photo of a piece with a sketch is not fetched for the wall')
    const zoom = `[...document.querySelectorAll('.gd-zoom')].find(b => b.textContent.trim() === ${JSON.stringify(L.zoom)})`
    await wait(`!!(${zoom})`, `close-up button (${lang})`)
    await evaluate(`(${zoom}).click()`)
    await wait(`!!document.querySelector('.gd-closeup img') && document.querySelector('.gd-closeup img').complete && document.querySelector('.gd-closeup img').naturalWidth > 0`, 'close-up photo')
    assert.ok((await evaluate(`document.querySelector('.gd-closeup img').src`)).includes('/showcase/11.webp'), 'the close-up is the QC photo')
    assert.ok((await evaluate(`document.querySelector('.gd-closeup').innerText`)).includes(L.back))
    await shot(`gallery-closeup-${lang}-${theme}.png`)
    // Esc puts the close-up away and keeps the detail open
    await command('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
    await wait(`!document.querySelector('.gd-closeup') && !!document.querySelector('.gd')`, 'close-up put away')
    // the next piece (uploaded by the workshop, no sketch) has no close-up button
    await evaluate(`document.querySelectorAll('.gd-step')[1].click()`)
    await wait(`document.querySelector('.gd .gd-card:not([aria-hidden]) .gd-title')?.textContent === 'Thư tay gửi mẹ'`, 'next piece')
    await sleep(300)
    assert.equal(await evaluate(`!!document.querySelector('.gd-zoom')`), false, 'no close-up without a sketch')
    await evaluate(`document.querySelector('.gd-close').click()`)
    await wait(`!document.querySelector('.gd')`, 'detail closed')
  }
  assert.ok(!log.some((l) => /\/catalog\/(papers|templates|pens)/.test(l)), 'no catalog call: ' + log.join(', '))

  // 3. No post yet: the wall is left out, the call to action stays, nothing breaks.
  state.showcase = [200, []]
  await prefs('en', 'dark')
  await open()
  await sleep(1500)
  assert.equal(await evaluate(`!!document.querySelector('.gw')`), false, 'no wall without posts')
  assert.ok(await evaluate(`!!document.querySelector('.lp-cta-card a')`), 'call to action stays')
  await shot('gallery-empty.png', '#queue')

  // 4. The server fails: the same.
  state.showcase = [500, { error: { code: 'INTERNAL', message: 'boom' } }]
  await prefs('vi', 'light')
  await open()
  await sleep(1500)
  assert.equal(await evaluate(`!!document.querySelector('.gw')`), false, 'no wall when the server fails')
  assert.ok(await evaluate(`!!document.querySelector('.lp-cta-card a')`), 'call to action stays')
  await shot('gallery-error.png', '#queue')

  assert.deepEqual(errors, [], errors.join('\n'))
  console.log('PASS: gallery wall (only showcase posts with their picture; title, description, order type and date in en/vi/ja, dark and light; old samples removed; no catalog call; empty list and server error hide the wall). All API calls intercepted.')
} finally {
  try { ws?.close() } catch { /* closing */ }
  browser?.kill()
  server.close()
}
