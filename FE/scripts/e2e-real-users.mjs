// End to end with real users: a real backend (FastAPI on PostgreSQL, providers in MOCK) and the seeded accounts, nothing
// intercepted. Each role signs in through the real sign-in form and walks its main screens; a JavaScript error or a 5xx
// answer from the API fails the run.
//
// Needs: the app built against the backend (VITE_API_BASE_URL) and served at E2E_APP (default http://127.0.0.1:4173), the
// backend at E2E_API (default http://127.0.0.1:8000), a Chromium/Edge at TECH_BROWSER_PATH. In CI the job `e2e_real_users`
// of .github/workflows/ci.yml sets all of it up. The accounts are the demo ones of the baseline SQL
// (BE/migrations/sql/AI-VHRS_database_postgresql.sql); never point this at production.
import assert from 'node:assert/strict'
import { readFile, mkdtemp, mkdir, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawn } from 'node:child_process'

const APP = (process.env.E2E_APP || 'http://127.0.0.1:4173').replace(/\/$/, '')
const API = (process.env.E2E_API || 'http://127.0.0.1:8000').replace(/\/$/, '')
const PASSWORD = process.env.E2E_PASSWORD || 'ChangeMe@123'
const SHOTS = process.env.E2E_SHOTS || ''
const browserPath = process.env.TECH_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
assert.ok(existsSync(browserPath), 'Set TECH_BROWSER_PATH to an installed Chromium/Edge executable')
assert.ok(!/onrender\.com|ai-vhrs\./.test(API), 'Refusing to run against the deployed backend: this test writes data')

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
if (SHOTS) await mkdir(SHOTS, { recursive: true })

// The backend and the app have to answer before the browser starts.
for (const [name, url] of [['backend', `${API}/openapi.json`], ['app', `${APP}/`]]) {
  let ok = false
  for (let i = 0; i < 90 && !ok; i++) { try { ok = (await fetch(url)).ok } catch { /* not up yet */ } if (!ok) await sleep(1000) }
  assert.ok(ok, `${name} did not answer at ${url}`)
}

const errors = []
const serverErrors = []
const steps = []
const step = async (name, fn) => {
  const t0 = Date.now()
  try { await fn(); steps.push(`ok   ${name} (${((Date.now() - t0) / 1000).toFixed(1)}s)`) }
  catch (e) { steps.push(`FAIL ${name}`); throw e }
}

/**
 * A browser of its own (fresh profile), with the helpers the steps use. Each role gets one: a full page load leaves the
 * previous page's notification stream open on the local backend for a while, and over plain HTTP/1.1 a browser opens at
 * most six connections to one host, so a single browser walking every role would end up waiting for free connections
 * (production is HTTP/2 and does not have that limit).
 */
async function openBrowser() {
  const dir = await mkdtemp(join(tmpdir(), 'vhrs-e2e-'))
  const browser = spawn(browserPath, ['--headless=new', '--no-sandbox', '--disable-extensions', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-background-networking', '--remote-debugging-port=0', `--user-data-dir=${dir}`, 'about:blank'], { stdio: 'ignore' })
  // A cold Chrome on a shared CI runner can take more than 10 s to write DevToolsActivePort: wait up to 30 s, the same as
  // the check-*-browser scripts, and stop at once with its exit code if it quit instead.
  let exited = null
  browser.once('exit', (code, signal) => { exited = signal ?? code })
  let debugPort
  for (let n = 0; n < 300 && !debugPort && exited === null; n++) { try { debugPort = Number((await readFile(join(dir, 'DevToolsActivePort'), 'utf8')).split('\n')[0]) } catch { await sleep(100) } }
  assert.ok(debugPort, exited === null ? 'Browser did not expose a debugging port within 30 s' : `Browser exited (${exited}) before exposing a debugging port`)
  const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json()
  const ws = new WebSocket(targets.find((v) => v.type === 'page').webSocketDebuggerUrl)
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject })
  let nextId = 0
  const pending = new Map()
  const command = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++nextId
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('CDP timeout: ' + method)) }, 20000)
    pending.set(id, { resolve: (v) => { clearTimeout(timer); resolve(v) }, reject: (e) => { clearTimeout(timer); reject(e) } })
    ws.send(JSON.stringify({ id, method, params }))
  })
  ws.onmessage = (message) => {
    const msg = JSON.parse(message.data)
    if (msg.id) { const p = pending.get(msg.id); pending.delete(msg.id); if (p) msg.error ? p.reject(new Error(JSON.stringify(msg.error))) : p.resolve(msg.result); return }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text)
    if (msg.method === 'Network.responseReceived') {
      const { url, status } = msg.params.response
      // 503 is how the backend says a provider is not configured (no file storage in CI: STORAGE_NOT_CONFIGURED), which the
      // app handles; any other 5xx is a server error.
      if (url.startsWith(API) && status >= 500 && status !== 503) serverErrors.push(`${status} ${url}`)
    }
  }
  await command('Runtime.enable')
  await command('Network.enable')
  await command('Page.enable')
  await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })

  const evaluate = async (expression) => {
    const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text)
    return r.result.value
  }
  const wait = async (expression, label, seconds = 30) => {
    const t0 = Date.now()
    for (let i = 0; i < seconds * 5; i++) {
      if (await evaluate(expression)) { if (Date.now() - t0 > 5000) console.log(`  slow (${((Date.now() - t0) / 1000).toFixed(1)}s): ${label}`); return }
      await sleep(200)
    }
    throw new Error(`Timed out: ${label}\nat ${await evaluate('location.href')}\n${(await evaluate('document.body.innerText')).slice(0, 1500)}`)
  }
  const go = async (path) => { await command('Page.navigate', { url: APP + path }); await sleep(300) }
  const shot = async (name) => {
    if (!SHOTS) return
    const { data } = await command('Page.captureScreenshot', { format: 'png' })
    await writeFile(join(SHOTS, name), Buffer.from(data, 'base64'))
  }
  // React keeps inputs controlled: set the value through the native setter, then tell React with an input event.
  const type = (selector, value) => evaluate(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)})
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, ${JSON.stringify(value)})
    el.dispatchEvent(new Event('input', { bubbles: true }))
  })()`)
  const noErrorLine = () => evaluate(`!document.querySelector('.lg-error')`)

  /** Signs in through the real form (`/login`), in English, closes the phone reminder if one opens, then opens `next`. */
  const signIn = async (email, next) => {
    await go('/')
    await evaluate(`localStorage.clear(); sessionStorage.clear(); localStorage.setItem('aivhrs-lang','en'); localStorage.setItem('aivhrs-theme','light')`)
    await go(`/login?next=${encodeURIComponent(next)}`)
    await wait(`!!document.querySelector('#entry-email') && !!document.querySelector('#entry-password')`, `sign-in form for ${email}`, 60)
    await type('#entry-email', email)
    await type('#entry-password', PASSWORD)
    await evaluate(`document.querySelector('.entry-login-submit').click()`)
    // Each role has its own home after sign-in (a Staff always lands on /staff), so open the screen under test afterwards.
    await wait(`!document.querySelector('#entry-password') && location.pathname !== '/login'`, `${email} is signed in`, 60)
    // The backend reminds internal accounts to add a phone number: "Later".
    for (let i = 0; i < 15; i++) {
      const closed = await evaluate(`(() => { const b = [...document.querySelectorAll('dialog[open] .entry-login-link')][0]; if (!b) return false; b.click(); return true })()`)
      if (closed) break
      await sleep(200)
    }
    {
      await go(next)
      await wait(`location.pathname === ${JSON.stringify(next.split('?')[0])}`, `${email} opens ${next}`)
    }
  }

  const close = () => { try { ws.close() } catch { /* closed */ } browser.kill() }
  return { evaluate, wait, go, shot, type, noErrorLine, signIn, close }
}

/** Runs one step in a browser of its own. */
const inBrowser = (name, fn) => step(name, async () => {
  const b = await openBrowser()
  try { await fn(b) } finally { b.close() }
})

try {
  await inBrowser('public: home page and the FR3 spec page', async ({ evaluate, wait, go, shot, type, noErrorLine, signIn }) => {
    await go('/')
    await wait(`!!document.querySelector('.lp-root')`, 'home page')
    await go('/robot')
    await wait(`!!document.querySelector('.fr3-sheet') && document.querySelectorAll('.fr3-row').length > 20`, 'spec page')
    await shot('e2e-robot.png')
  })

  await inBrowser('customer: sign in, account, a draft saved on the server, listed in drafts', async ({ evaluate, wait, go, shot, type, noErrorLine, signIn }) => {
    await signIn('customer@example.com', '/account')
    await wait(`!!document.querySelector('.ac')`, 'account page')
    await wait(`document.body.innerText.includes('customer@example.com') || document.body.innerText.includes('Demo Customer')`, 'the account is the signed-in customer')
    await go('/create-order#mode=text')
    await wait(`!!document.querySelector('.co-text')`, 'create order, text mode', 60)
    await type('.co-text', 'Bình an hạnh phúc')
    await wait(`/^\\/create-order\\/draft\\/\\d+/.test(location.pathname)`, 'the draft was created on the server (address follows)', 60)
    const draftId = await evaluate(`Number(location.pathname.split('/').pop())`)
    assert.ok(draftId > 0, 'draft id')
    await sleep(1500) // let the autosave of the words reach the server
    await go('/account/drafts')
    await wait(`document.querySelectorAll('.dr-item').length >= 1`, 'the draft is listed under Account > Drafts')
    await shot('e2e-customer-drafts.png')
    assert.ok(await noErrorLine(), 'no error on the drafts page')
  })

  await inBrowser('staff: sign in, the order queue loads', async ({ evaluate, wait, go, shot, type, noErrorLine, signIn }) => {
    await signIn('staff@netviet.vn', '/staff/review')
    await wait(`!!document.querySelector('.ws-staff') && !!document.querySelector('.ol-scroll') && !document.querySelector('.ol-scroll[aria-busy="true"]')`, 'staff queue', 60)
    assert.ok(await noErrorLine(), 'no error on the staff queue')
    await shot('e2e-staff-queue.png')
  })

  await inBrowser('manager: sign in, the catalog lists the seeded paper', async ({ evaluate, wait, go, shot, type, noErrorLine, signIn }) => {
    await signIn('manager@netviet.vn', '/staff/catalog')
    await wait(`document.querySelectorAll('.mt-items li').length > 0`, 'catalog materials from the seed', 60)
    assert.ok(await noErrorLine(), 'no error on the catalog')
    await shot('e2e-manager-catalog.png')
  })

  await inBrowser('admin: sign in, the accounts list shows the demo customer', async ({ evaluate, wait, go, shot, type, noErrorLine, signIn }) => {
    await signIn('admin@netviet.vn', '/admin/accounts')
    await wait(`document.body.innerText.includes('customer@example.com')`, 'accounts list', 60)
    assert.ok(await noErrorLine(), 'no error on the accounts page')
    await shot('e2e-admin-accounts.png')
  })

  assert.deepEqual(errors, [], 'JavaScript errors in the page')
  assert.deepEqual(serverErrors, [], 'The API answered 5xx')
  console.log(steps.join('\n'))
  console.log('e2e with real users: all passed')
} catch (e) {
  console.log(steps.join('\n'))
  if (errors.length) console.log('Page errors:\n' + errors.join('\n'))
  if (serverErrors.length) console.log('API 5xx:\n' + serverErrors.join('\n'))
  throw e
}
