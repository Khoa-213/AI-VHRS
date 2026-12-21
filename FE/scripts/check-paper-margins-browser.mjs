// The Manager sets a paper's margins on its sheet picture (owner 2026-12-21, `SheetMargins.tsx`): the paper's page shows the
// picture with the writing area and lines in use; in Edit, "Adjust margins on the picture" opens the picture large, the
// frame's sides are dragged with the mouse or moved with the arrow keys, "Use this frame" puts the margins into the draft
// and Save sends them. Every API call is answered by fixtures. Run after `npm run build`; PAPER_SHOTS=<dir> saves screenshots.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, writeFile, mkdtemp, mkdir } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { closeBrowserOnStop } from './close-browser-on-stop.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const edge = [
  process.env.TECH_BROWSER_PATH,
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].filter(Boolean).find((p) => existsSync(p))
assert.ok(edge, 'Set TECH_BROWSER_PATH to an installed Chromium/Edge executable')
assert.ok(existsSync(join(root, 'dist/index.html')), 'Run npm run build first')
const shots = process.env.PAPER_SHOTS
if (shots) await mkdir(shots, { recursive: true })
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-paper-margins-browser-'))
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const now = new Date().toISOString()

// A 130 x 170 mm ruled sheet whose lines run from 18 mm to 112 mm, while the stored margins say 35.1 mm on the left: the
// reading of paper 5270 before the fix.
const W = 130, H = 170
const FACE = `<svg xmlns="http://www.w3.org/2000/svg" width="650" height="850" viewBox="0 0 ${W} ${H}"><rect width="${W}" height="${H}" fill="#d9d1c4"/>` +
  Array.from({ length: 16 }, (_, i) => `<line x1="18" x2="112" y1="${34.2 + i * 6.31}" y2="${34.2 + i * 6.31}" stroke="#333" stroke-width="0.4"/>`).join('') +
  '<circle cx="8" cy="60" r="12" fill="#556"/><rect x="118" y="70" width="12" height="16" fill="#445"/></svg>'
const spec = (value) => ({ value, source: 'ASSUMED', note: 'Tự lấy từ ảnh mặt giấy đã tải lên, chưa đo trên giấy thật.' })
let paper = {
  id: 5270, code: 'PAP-B6-001', name: 'Giấy Vintage Letter', gsm: 120, surface: 'PLAIN', size: 'B6', unit_price: '10000', stock_qty: 40, is_active: true,
  orientation: 'PORTRAIT', sheet_width_mm: '130', sheet_height_mm: '170', sheet: '130x170', sheet_mm: [W, H], sheet_measured: true,
  specs: { margin_top_mm: spec(5), margin_bottom_mm: spec(32.7), margin_left_mm: spec(35.1), margin_right_mm: spec(16.7), first_line_mm: spec(34.2), line_pitch_mm: spec(6.31) },
  image_url: null, face_url: 'https://media.test/papers/5270/face.svg',
}
const patches = []

function answer(method, path, body) {
  if (path === '/me') return { id: 4, email: 'manager@example.test', full_name: 'Manager Thử', role: 'MANAGER', status: 'ACTIVE', addresses: [], created_at: now }
  if (path === '/manager/papers' && method === 'GET') return [paper]
  if (path === `/manager/papers/${paper.id}` && method === 'PATCH') {
    patches.push(body)
    const w = body.writing ?? {}
    paper = { ...paper, specs: { ...paper.specs, ...Object.fromEntries(Object.entries(w).map(([k, v]) => [k, { value: v, source: 'MEASURED' }])) } }
    return paper
  }
  if (path.endsWith('/notifications')) return { items: [], unread_count: 0, next_before_id: null }
  if (path.endsWith('/unread-count')) return { unread: 0, unread_count: 0 }
  if (path.includes('conversations')) return { items: [] }
  if (path === '/workshop/queue-counts') return { pool: 0, mine: {} }
  if (path.startsWith('/manager/')) return []
  return { items: [], total: 0, page: 1, page_size: 50 }
}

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
  browser = spawn(edge, ['--headless=new', '--no-sandbox', '--disable-extensions', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--remote-debugging-port=0', `--user-data-dir=${scratch}`, 'about:blank'], { windowsHide: true, stdio: 'ignore' })
  closeBrowserOnStop(browser)
  let debugPort
  for (let n = 0; n < 300; n++) { try { debugPort = Number((await readFile(join(scratch, 'DevToolsActivePort'), 'utf8')).split('\n')[0]); break } catch { await sleep(100) } }
  assert.ok(debugPort, 'Browser did not expose a debugging port')
  const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json()
  ws = new WebSocket(targets.find((v) => v.type === 'page').webSocketDebuggerUrl)
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j })
  let nextId = 0
  const pending = new Map()
  const command = (method, params = {}) => new Promise((r, j) => { const id = ++nextId; const timer = setTimeout(() => { pending.delete(id); j(new Error('CDP timeout: ' + method)) }, 20000); pending.set(id, { method, resolve: (v) => { clearTimeout(timer); r(v) }, reject: (e) => { clearTimeout(timer); j(e) } }); ws.send(JSON.stringify({ id, method, params })) })
  const headers = (mime, extra = []) => [{ name: 'Content-Type', value: mime }, { name: 'Access-Control-Allow-Origin', value: '*' }, { name: 'Access-Control-Allow-Headers', value: '*' }, { name: 'Access-Control-Allow-Methods', value: 'GET,POST,PATCH,PUT,DELETE,OPTIONS' }, { name: 'Access-Control-Expose-Headers', value: 'Content-Disposition' }, ...extra]
  const fulfill = (id, data, code = 200, mime = 'application/json', extra = []) => command('Fetch.fulfillRequest', { requestId: id, responseCode: code, responseHeaders: headers(mime, extra), body: (Buffer.isBuffer(data) ? data : Buffer.from(JSON.stringify(data))).toString('base64') })

  ws.onmessage = async (message) => {
    const msg = JSON.parse(message.data)
    if (msg.id) { const p = pending.get(msg.id); pending.delete(msg.id); if (p) {
      if (p.method.startsWith('Fetch.') && msg.error?.message === 'Invalid InterceptionId.') p.resolve({})
      else if (msg.error) p.reject(new Error(JSON.stringify(msg.error)))
      else p.resolve(msg.result)
    } return }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text)
    if (msg.method !== 'Fetch.requestPaused') return
    const { requestId, request } = msg.params
    const u = new URL(request.url)
    if (u.hostname === '127.0.0.1') return void command('Fetch.continueRequest', { requestId })
    if (u.hostname === 'media.test') return void fulfill(requestId, Buffer.from(FACE), 200, 'image/svg+xml')
    if (request.method === 'OPTIONS') return void fulfill(requestId, {})
    const path = u.pathname.replace(/^.*\/api\/v1/, '')
    try {
      if (path.endsWith('/stream')) return void fulfill(requestId, Buffer.from('event: ready\ndata: {"unread_count":0}\n\n'), 200, 'text/event-stream')
      await fulfill(requestId, answer(request.method, path, request.postData ? JSON.parse(request.postData) : null))
    } catch (e) { errors.push(e.message); await fulfill(requestId, { error: { code: 'TEST_ERROR', message: e.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  const asRole = (role) => command('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.setItem('aivhrs-auth',JSON.stringify({access:'test-only',refresh:'test-only'}));localStorage.setItem('aivhrs-user',JSON.stringify({id:4,name:'Manager Thử',role:'staff',apiRole:'${role}'}));if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');` })
  await asRole('MANAGER')
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 150; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}\n${(await evaluate('document.body.innerText')).slice(0, 500)}`) }
  const shot = async (name) => {
    if (!shots) return
    await sleep(250)
    const { data } = await command('Page.captureScreenshot', { format: 'png' })
    await writeFile(join(shots, `${name}.png`), Buffer.from(data, 'base64'))
  }
  const mouse = (type, x, y) => command('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1 })
  const values = () => evaluate(`[...document.querySelectorAll('.smx-values dd')].map((d) => parseFloat(d.textContent))`)

  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await command('Page.navigate', { url: `http://127.0.0.1:${port}/staff/catalog` })
  await wait(`document.readyState === 'complete'`, 'first load')
  await evaluate(`localStorage.setItem('aivhrs-lang', 'vi')`)
  await command('Page.reload')
  await wait(`[...document.querySelectorAll('.mt-item')].some((b) => b.textContent.includes('Vintage Letter'))`, 'the paper in the list')
  await evaluate(`[...document.querySelectorAll('.mt-item')].find((b) => b.textContent.includes('Vintage Letter')).click()`)

  // ---- the paper's page: the picture with the writing area in use (the wrong 35.1 mm is plain to see)
  await wait(`!!document.querySelector('.mt-shots .smx-face .smx-area')`, 'the sheet picture with its writing area')
  assert.equal(await evaluate(`Number(document.querySelector('.mt-shots .smx-face .smx-area').getAttribute('x'))`), 35.1)
  assert.ok(await evaluate(`(() => { const s = document.querySelector('.mt-shots .smx-face').getBoundingClientRect(); return Math.abs(s.width / s.height - ${W / H}) < 0.02 })()`), 'the paper page shows the sheet in its proportion')
  assert.equal(await evaluate(`document.querySelectorAll('.mt-shots .smx-face .smx-line').length`), 17, 'the printed lines inside the writing area')
  await shot('paper-page-vi')

  // ---- Edit, then the margins on the picture
  await evaluate(`document.querySelector('.mt-actions .vh-btn--primary').click()`)
  await wait(`!!document.querySelector('.sh-adjust')`, 'the button that opens the picture')
  await evaluate(`document.querySelector('.sh-adjust').click()`)
  await wait(`!!document.querySelector('dialog.smx[open] .smx-sheet')`, 'the picture large')
  assert.deepEqual(await values(), [5, 32.7, 35.1, 16.7], 'the frame starts from the margins in the draft')

  // drag the left side from 35.1 mm to where the lines start (18 mm)
  const box = await evaluate(`(() => { const r = document.querySelector('.smx-sheet image').getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height } })()`)
  const px = (mm) => box.x + mm / W * box.w
  const midY = box.y + box.h / 2
  assert.ok(Math.abs(box.w / box.h - W / H) < 0.01, 'the picture keeps the sheet\'s proportion')
  assert.ok(await evaluate(`(() => { const s = document.querySelector('.smx-sheet').getBoundingClientRect(), i = document.querySelector('.smx-sheet image').getBoundingClientRect(); return Math.abs(s.width - i.width) < 2 && Math.abs(s.height - i.height) < 2 })()`), 'no empty band beside the sheet')
  await mouse('mousePressed', px(35.1), midY)
  for (const mm of [30, 25, 20, 18]) await mouse('mouseMoved', px(mm), midY)
  await mouse('mouseReleased', px(18), midY)
  const afterDrag = await values()
  assert.ok(Math.abs(afterDrag[2] - 18) <= 0.3, `left side dragged to 18 mm, got ${afterDrag[2]}`)
  assert.deepEqual([afterDrag[0], afterDrag[1], afterDrag[3]], [5, 32.7, 16.7], 'the other sides stay')

  // the right side with the keyboard: ArrowRight takes it towards its edge (smaller margin), Shift moves 5 mm
  const key = (side, k, shift = false) => evaluate(`document.querySelectorAll('.smx-side')[${side}].dispatchEvent(new KeyboardEvent('keydown', { key: '${k}', shiftKey: ${shift}, bubbles: true }))`)
  await key(3, 'ArrowRight'); await key(3, 'ArrowRight'); await key(3, 'ArrowRight')
  assert.equal((await values())[3], 15.2, 'arrow keys move a side by 0.5 mm')
  await key(3, 'ArrowLeft', true)
  assert.equal((await values())[3], 20.2, 'Shift moves it by 5 mm')
  await key(3, 'ArrowRight', true); await key(3, 'ArrowLeft'); await key(3, 'ArrowLeft'); await key(3, 'ArrowLeft')
  assert.equal((await values())[3], 16.7)
  // a side cannot leave less than 10 mm to write in
  for (let i = 0; i < 30; i++) await key(2, 'ArrowRight', true)
  assert.equal((await values())[2], W - 16.7 - 10, 'the frame keeps 10 mm to write in')
  for (let i = 0; i < 30; i++) await key(2, 'ArrowLeft', true)
  assert.equal((await values())[2], 0, 'and stays on the sheet')
  await mouse('mousePressed', px(0), midY)
  await mouse('mouseMoved', px(18), midY)
  await mouse('mouseReleased', px(18), midY)
  await shot('margins-dialog-vi')

  // ---- Cancel keeps the draft as it was; "Use this frame" puts the margins into it
  await evaluate(`document.querySelector('.smx footer .vh-btn--ghost').click()`)
  await wait(`!document.querySelector('dialog.smx')`, 'closed by Cancel')
  const field = (i) => evaluate(`document.querySelectorAll('.wk-lines .wk-form')[0].querySelectorAll('input')[${i}].value`)
  assert.equal(await field(2), '35.1', 'Cancel changes nothing')
  await evaluate(`document.querySelector('.sh-adjust').click()`)
  await wait(`!!document.querySelector('dialog.smx[open]')`, 'open again')
  await mouse('mousePressed', px(35.1), midY)
  await mouse('mouseMoved', px(18), midY)
  await mouse('mouseReleased', px(18), midY)
  const left = (await values())[2]
  await evaluate(`document.querySelector('.smx footer .vh-btn--primary').click()`)
  await wait(`!document.querySelector('dialog.smx')`, 'closed by Use this frame')
  assert.equal(Number(await field(2)), left, 'the left margin in the draft')
  assert.equal(await evaluate(`!!document.querySelector('.mt-sect-chg')`), true, 'the sheet section is marked changed')

  // ---- Save sends the margins (the Manager's own values from now on)
  await evaluate(`[...document.querySelectorAll('.vh-btn--primary')].filter((b) => !b.closest('.smx')).pop().click()`)
  for (let i = 0; i < 50 && !patches.length; i++) await sleep(100)
  assert.equal(patches.length, 1, 'one PATCH')
  assert.equal(patches[0].writing.margin_left_mm, left)
  assert.equal(patches[0].writing.margin_right_mm, 16.7)
  await wait(`Number(document.querySelector('.mt-shots .smx-face .smx-area')?.getAttribute('x')) === ${left}`, 'the page shows the new frame')
  await shot('paper-page-after-vi')

  // ---- every language: no key left untranslated in the dialog
  for (const lang of ['en', 'ja']) {
    await evaluate(`localStorage.setItem('aivhrs-lang', '${lang}')`)
    await command('Page.reload')
    await wait(`[...document.querySelectorAll('.mt-item')].some((b) => b.textContent.includes('Vintage Letter'))`, `list (${lang})`)
    await evaluate(`[...document.querySelectorAll('.mt-item')].find((b) => b.textContent.includes('Vintage Letter')).click()`)
    await wait(`!!document.querySelector('.mt-actions .vh-btn--primary')`, `page (${lang})`)
    await evaluate(`document.querySelector('.mt-actions .vh-btn--primary').click()`)
    await wait(`!!document.querySelector('.sh-adjust')`, `edit (${lang})`)
    await evaluate(`document.querySelector('.sh-adjust').click()`)
    await wait(`!!document.querySelector('dialog.smx[open]')`, `dialog (${lang})`)
    const text = await evaluate(`document.querySelector('dialog.smx').innerText + document.querySelector('.sh-adjust').innerText`)
    assert.ok(!/mg\.sh\./.test(text), `raw key in ${lang}: ${text}`)
    await shot(`margins-dialog-${lang}`)
  }

  assert.deepEqual(errors, [], 'no page errors')
  console.log('PASS: the paper page shows the sheet picture with the writing area and lines in use; in Edit the margins are set on the picture (drag a side, arrow keys, 0.5 / 5 mm, 10 mm kept to write in, Cancel changes nothing, Use this frame fills the draft), Save sends them; vi/en/ja. API fixtures only.')
} finally {
  ws?.close(); browser?.kill(); server.closeAllConnections(); server.close()
}
