
// Real Edge DOM smoke test, with all API/storage calls intercepted. No production credentials or data.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, mkdtemp } from 'node:fs/promises'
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
const scratch = await mkdtemp(join(tmpdir(), 'vhrs-admin-browser-'))
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const now = '2026-10-25T00:00:00Z'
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
const patches = []          // what the account form sent
const sent = []             // what the settings page sent: [method, path, body]
// Settings as the backend lists them (2026-11-30): each says what it is, so the page has an editor for every one. The last
// one stands for a setting added later, which the page has no words for: in Vietnamese it shows the backend's label, in English and Japanese its key (a technical identifier), never Vietnamese.
const setting = (key, value, meta, label = key) => ({ key, label, value, is_default: true, updated_by: null, updated_at: null, ...meta })
const days = (min, max) => ({ type: 'int', min, max })
const settingRows = [
  setting('quotation_valid_days', 7, days(1, 60)),
  setting('pickup_overdue_days', 7, days(1, 180)), setting('pickup_overdue_remind_days', 1, days(1, 30)),
  setting('pickup_cancel_after_contact_days', 7, days(1, 180)), setting('pickup_cancel_unreachable_days', 3, days(1, 180)),
  setting('order_types_enabled', ['OT1_COPY_RESTORE', 'OT3_TEMPLATE'], { type: 'order_types' }),
  setting('photo_purge_enabled', false, { type: 'bool' }),
  setting('ai_assistant_enabled', true, { type: 'bool' }), setting('ot1_recovery_engine', 'v2', { type: 'choice', options: ['v1', 'v2'] }),
  setting('something_added_later', 4, days(0, 9), 'Tham số thêm sau'),
]
// Run-time switches. `live` payments cannot be chosen: the server has no live keys, and says so.
const sw = (key, kind, value, sensitive, options = [], group = 'ops', span = {}) => ({ key, label: key, group, kind, options, ...span, value, server_value: value, overridden: false, sensitive, updated_by_name: null, updated_at: null })
const modes = (live) => ['mock', 'sandbox', 'live'].map((value) => ({ value, available: value !== 'live' || live, why: value === 'live' && !live ? 'Máy chủ chưa có khoá VNPay thật.' : null }))
const switchRows = [
  sw('background_jobs_enabled', 'bool', false, false), sw('enable_docs', 'bool', false, false),
  sw('phone_reminders_enabled', 'bool', true, false), sw('motion_validation_required', 'bool', true, false),
  // a number switch (2026-11-30, second batch): its range and unit come from the backend
  sw('max_failed_logins', 'int', 5, false, [], 'security', { min: 3, max: 20, unit: 'times' }),
  sw('sms_text_notifications_enabled', 'bool', false, true, [], 'sms'),
  sw('sms_mode', 'choice', 'mock', true, ['mock', 'esms', 'speedsms', 'speedsms2fa'].map((value) => ({ value, available: true, why: null })), 'sms'),
  sw('esms_sandbox', 'bool', true, true, [], 'sms'), sw('carrier_mode', 'choice', 'mock', true, modes(true), 'carrier'),
  sw('payment_mode', 'choice', 'mock', true, modes(false), 'payment'), sw('allow_test_payments', 'bool', true, true, [], 'payment'),
  sw('gateway_momo_enabled', 'bool', true, true, [], 'payment'),
  sw('added_by_a_later_backend', 'bool', true, false, [], 'a_group_added_later'),
  // third batch (2026-11-30): maintenance, and text switches (a message, a model name the server has no key for)
  sw('maintenance_mode', 'choice', 'off', true, ['off', 'customers', 'all'].map((value) => ({ value, available: true, why: null })), 'maintenance'),
  sw('maintenance_message', 'text', null, false, [], 'maintenance', { max_length: 300, note: null }),
  sw('gemini_model', 'text', null, true, [], 'ai', { max_length: 100, note: 'Máy chủ chưa có khoá của nhà cung cấp này: đổi mô hình chưa có tác dụng.' }),
]
const state = { maintenance: 'off', blocked: false }     // what the dashboard reports, and whether every call is refused for maintenance
const announcements = []
// Account 19: signing in is locked for a while by wrong passwords, two devices are signed in (2026-11-30, second batch).
const tech = { id: 19, email: 'tech@example.test', full_name: 'Lan Tech', phone: null, role: 'TECHNICAL_STAFF', status: 'ACTIVE', addresses: [],
  created_at: '2026-10-25T00:00:01Z', last_login_at: '2026-10-24T08:00:00Z', login_locked_until: '2099-01-01T10:30:00Z', failed_login_count: 0, active_sessions: 2 }
let resetMails = 0
const PASSWORD = 'right-password'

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
  // once the browser connection closes no answer can come: settle what is still waiting (the logout the page sends right after
  // signing out) instead of letting its 15 s timer fail the run after every check passed
  ws.onclose = () => { for (const p of pending.values()) p.resolve({}); pending.clear() }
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
    let data = {}
    try {
      const account={id:17,email:'admin@example.test',full_name:'Preview',role:'ADMIN',status:'ACTIVE',addresses:[],created_at:now}
      const page={items:[],total:0,page:1,page_size:100}
      // maintenance, as an account that is kept out sees it: every call is refused, with the Admin's own words
      if(state.blocked && !path.startsWith('/auth/')) return void fulfill(requestId,{error:{code:'MAINTENANCE',message:'Back at 10 pm',details:{scope:'all',note:'Back at 10 pm'}}},503)
      if(path==='/me') data=account
      else if(path==='/admin/announcements' && request.method==='GET') data={sent:announcements,audience:{CUSTOMER:12,STAFF:3,TECHNICAL_STAFF:2,MANAGER:1,ADMIN:1}}
      else if(path==='/admin/announcements') {
        const body=JSON.parse(request.postData||'{}'); sent.push(['POST',path,body])
        if(body.password!==PASSWORD) return void fulfill(requestId,{error:{code:'PASSWORD_INCORRECT',message:'Mật khẩu xác nhận không đúng.'}},403)
        announcements.unshift({id:announcements.length+1,sent_at:now,by_name:'Preview',title:body.title,body:body.body,roles:body.roles,email:body.email,recipients:15})
        data={recipients:15,email:body.email,roles:body.roles}
      }
      else if(path==='/admin/dashboard') data={generated_at:now,database_ms:48,accounts:{by_role:{ADMIN:{ACTIVE:1,LOCKED:2}},new_last_7_days:1,active_sessions:1},robots:{total:1,online:1,by_status:{IDLE:1}},integrations:[],background_jobs:{enabled:true,interval_seconds:60,last_run:null},notifications:{emails_failed_last_24h:3},maintenance:{mode:state.maintenance,message:null}}
      else if(path==='/admin/accounts') {
        const rows=[account,{...account,id:18,role:'STAFF',created_at:'2026-10-25T00:00:02Z'},tech]
        data={...page,items:u.searchParams.get('login_locked')==='true'?rows.filter((a)=>a.login_locked_until):rows,total:3}
      }
      else if(path.startsWith('/admin/accounts/19')) {
        const body=JSON.parse(request.postData||'{}'); if(request.method!=='GET') sent.push([request.method,path,body])
        if(path.endsWith('/unlock-login')) { tech.login_locked_until=null; data=tech }
        else if(path.endsWith('/sessions')) data=[{created_at:'2026-10-24T08:00:00Z',expires_at:'2026-10-31T08:00:00Z',ip_address:'203.0.113.7',user_agent:'Chrome on Windows'},{created_at:'2026-10-23T08:00:00Z',expires_at:'2026-10-30T08:00:00Z',ip_address:null,user_agent:null}]
        else if(path.endsWith('/sessions/revoke')) { data={revoked:tech.active_sessions}; tech.active_sessions=0 }
        else if(path.endsWith('/password-reset-email')) {
          if(++resetMails>1) return void fulfill(requestId,{error:{code:'OTP_RESEND_TOO_SOON',message:'Vui lòng chờ 60 giây rồi gửi lại mã.',details:{retry_after:60}}},429)
          data=tech
        }
        else if(path.endsWith('/password')) {
          if(body.password!==PASSWORD) return void fulfill(requestId,{error:{code:'PASSWORD_INCORRECT',message:'Mật khẩu xác nhận không đúng.'}},403)
          tech.active_sessions=0; data=tech
        }
        else if(request.method==='PATCH') { Object.assign(tech,body.full_name?{full_name:body.full_name}:{},'phone' in body?{phone:body.phone}:{}); data=tech }
      }
      else if(path==='/admin/mail/test') { sent.push(['POST',path,{}]); data={sent:true,mode:'CONSOLE',to:'admin@example.test',error:null} }
      else if(path==='/admin/rate-limits/reset') { sent.push(['POST',path,JSON.parse(request.postData||'{}')]); data={cleared:3} }
      // D05: account 18 still holds two orders and a job. The change is refused until it is forced with a reason.
      else if(path==='/admin/accounts/18' && request.method==='PATCH') {
        const body=JSON.parse(request.postData||'{}'); patches.push(body)
        if(!body.force) return void fulfill(requestId,{error:{code:'ACCOUNT_HAS_OPEN_WORK',message:'Tài khoản còn giữ việc.',details:{orders:[101,102],jobs:[7]}}},409)
        assert.ok(body.reason && body.reason.trim(),'A forced change needs a reason')
        data={...account,id:18,role:'STAFF',status:body.status}
      }
      else if(path==='/admin/audit-logs') data=page
      else if(path==='/admin/integrations') data=[]
      else if(path==='/admin/settings') data=settingRows
      else if(path.startsWith('/admin/settings/') && request.method==='PUT') {
        const body=JSON.parse(request.postData||'{}'); sent.push(['PUT',path,body])
        const row=settingRows.find((s)=>path.endsWith('/'+s.key)); row.value=body.value; row.is_default=false; data=row
      }
      else if(path==='/admin/runtime-switches') data=switchRows
      else if(path.startsWith('/admin/runtime-switches/')) {
        const body=JSON.parse(request.postData||'{}'); sent.push([request.method,path,body])
        const row=switchRows.find((s)=>path.split('/')[3]===s.key)
        // What the backend asks of a switch that touches money or paid messages: a reason and the Admin's own password.
        if(row.sensitive) {
          if(!body.reason || body.reason.length<10) return void fulfill(requestId,{error:{code:'REASON_REQUIRED',message:'Cần lý do.'}},422)
          if(body.password!==PASSWORD) return void fulfill(requestId,{error:{code:'PASSWORD_INCORRECT',message:'Mật khẩu không đúng.'}},403)
        }
        if(path.endsWith('/reset')) Object.assign(row,{value:row.server_value,overridden:false,updated_by_name:null})
        else Object.assign(row,{value:body.value,overridden:true,updated_by_name:'Preview',updated_at:now})
        data=row
      }
      else if(path.endsWith('/notifications')) data={items:[],unread_count:0,next_before_id:null}
      else if(path.endsWith('/stream')) return void fulfill(requestId,Buffer.from('event: ready\ndata: {"unread_count":0}\n\n'),200,'text/event-stream')
      else if(path.includes('conversations')) data=path.endsWith('unread-count')?{unread_count:0}:page
      await fulfill(requestId, data)
    } catch (e) { errors.push(e.message); await fulfill(requestId, { error: { code: 'TEST_ERROR', message: e.message } }, 500) }
  }
  await command('Page.enable'); await command('Runtime.enable')
  await command('Fetch.enable', { patterns: [{ urlPattern: '*' }] })
  await command('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.setItem('aivhrs-auth',JSON.stringify({access:'test-only',refresh:'test-only'}));localStorage.setItem('aivhrs-user',JSON.stringify({id:17,name:'Browser Test',role:'admin',apiRole:'ADMIN'}));if(!localStorage.getItem('aivhrs-lang'))localStorage.setItem('aivhrs-lang','en');` })
  const evaluate = async (expression) => { const r = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.text); return r.result.value }
  const wait = async (expression, label) => { for (let i = 0; i < 120; i++) { if (await evaluate(expression).catch(() => false)) return; await sleep(100) } throw new Error(`Timed out: ${label}`) }
  const button = (text) => `[...document.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(text)})`
  const click = async (text) => { await wait(`!!(${button(text)}) && !(${button(text)}).disabled && !(${button(text)}).closest('fieldset:disabled')`, text); await evaluate(`(${button(text)}).click()`); await sleep(100) }

  const go=async(route)=>{await command('Page.navigate',{url:`http://127.0.0.1:${port}${route}`});await wait(`!!document.querySelector('.adm-card')`,'page')}
  await go('/admin')
  for(const theme of ['light','dark']) for(const lang of ['vi','ja']) for(const width of [1440,390]) {
    await evaluate(`localStorage.setItem('aivhrs-theme','${theme}');localStorage.setItem('aivhrs-lang','${lang}')`)
    await command('Emulation.setDeviceMetricsOverride',{width,height:1000,deviceScaleFactor:1,mobile:width<500})
    await go('/admin')
    assert.equal(await evaluate(`document.documentElement.dataset.theme`),theme)
    const beforeThemeColor=await evaluate(`getComputedStyle(document.querySelector('.adm-app')).backgroundColor`)
    await evaluate(`document.querySelector('.adm-theme button:${theme==='dark'?'first':'last'}-child').click()`)
    assert.equal(await evaluate(`document.documentElement.dataset.theme`),theme==='dark'?'light':'dark')
    assert.notEqual(await evaluate(`getComputedStyle(document.querySelector('.adm-app')).backgroundColor`),beforeThemeColor,'Palette switches')
    await evaluate(`document.querySelector('.adm-theme button:${theme==='light'?'first':'last'}-child').click()`)
    assert.equal(await evaluate(`localStorage.getItem('aivhrs-theme')`),theme,'Theme preference saved')
    await command('Page.reload'); await wait(`!!document.querySelector('.adm-card')`,'theme reload')
    assert.equal(await evaluate(`document.documentElement.dataset.theme`),theme,'Theme survives reload')
    assert.equal(await evaluate(`document.querySelector('.adm-theme button:${theme==='light'?'first':'last'}-child').getAttribute('aria-pressed')`),'true')
    await wait(`!!document.querySelector('.adm-kpi--link')`,'widget')
    await evaluate(`document.querySelector('.adm-kpi--link').click()`)
    await wait(`!!document.querySelector('.adm-back')`,'back button')
    assert.equal(await evaluate(`document.querySelector('.adm-back').getAttribute('href')`),'/admin')
    await wait(`!!document.querySelector('.adm-select-trigger')`,'select')
    await evaluate(`document.querySelector('.adm-select-trigger').focus();document.querySelector('.adm-select-trigger').click()`)
    await wait(`!!document.querySelector('[role=listbox]')`,'popup')
    assert.ok(await evaluate(`(()=>{const r=document.querySelector('[role=listbox]').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight})()`),'Popup stays in viewport')
    await evaluate(`document.querySelector('[role=option]:nth-child(2)').click()`)
    await wait(`!document.querySelector('[role=listbox]')`,'selected and closed')
    assert.equal(await evaluate(`document.activeElement.getAttribute('role')`),'combobox')
    await evaluate(`document.querySelector('.adm-select-trigger').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}))`)
    await wait(`!!document.querySelector('[role=listbox]')`,'keyboard open')
    await evaluate(`document.querySelector('.adm-select-trigger').dispatchEvent(new KeyboardEvent('keydown',{key:'End',bubbles:true}));`)
    await evaluate(`document.querySelector('.adm-select-trigger').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));`)
    await wait(`!document.querySelector('[role=listbox]')`,'keyboard select')
    await evaluate(`document.querySelector('.adm-select-trigger').click()`)
    await wait(`!!document.querySelector('[role=listbox]')`,'reopen')
    await evaluate(`document.querySelector('.adm-select-trigger').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))`)
    await wait(`!document.querySelector('[role=listbox]')`,'escape')
    await evaluate(`document.querySelector('.adm-select-trigger').click()`); await wait(`!!document.querySelector('[role=listbox]')`,'outside test');
    await evaluate(`document.querySelector('.adm-h1').dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}))`); await wait(`!document.querySelector('[role=listbox]')`,'outside closes');
    await evaluate(`document.querySelector('.adm-back').click()`)
    await wait(`location.pathname==='/admin' && !document.querySelector('.adm-back')`,'returned')
    for(const route of ['/admin/audit','/admin/settings']) {
      await go(route);assert.ok(await evaluate(`!!document.querySelector('.adm-back')`))
      if(route==='/admin/audit') {
        await evaluate(`document.querySelector('.adm-select-trigger').focus();document.querySelector('.adm-select-trigger').click()`)
        await wait(`!!document.querySelector('[role=listbox]')`,'audit dropdown')
        assert.equal(await evaluate(`getComputedStyle(document.querySelector('[role=listbox]')).scrollbarWidth`),'none','Scrollbar hidden')
        assert.ok(await evaluate(`(()=>{const e=document.querySelector('[role=listbox]');return e.scrollHeight>e.clientHeight})()`),'List can scroll')
        await evaluate(`document.querySelector('[role=listbox]').scrollTop=100`)
        assert.ok(await evaluate(`document.querySelector('[role=listbox]').scrollTop>0`),'Scrolling still works')
        await evaluate(`document.querySelector('.adm-select-trigger').dispatchEvent(new KeyboardEvent('keydown',{key:'End',bubbles:true}))`)
        await evaluate(`document.querySelector('.adm-select-trigger').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))`)
        await wait(`!document.querySelector('[role=listbox]')`,'last audit kind selected')

      }
    }
    assert.ok(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'No overflow')
  }
  await go('/admin/accounts')
  await wait(`!!document.querySelector('.adm-person-act button')`,'accounts loaded')
  await evaluate(`[...document.querySelectorAll('.adm-person-act button')].at(-1).click()`)
  await wait(`!!document.querySelector('.adm-edit .adm-select-trigger')`,'edit select')
  assert.equal(await evaluate(`document.querySelector('.adm-edit .adm-select-trigger').disabled`),true,'Self role stays disabled')
  // D05: locking an account that still holds work shows what it holds and offers "Apply anyway" only with a reason.
  await evaluate(`localStorage.setItem('aivhrs-lang','en')`)
  await go('/admin/accounts')
  await wait(`!!document.querySelector('.adm-person-act button')`,'accounts loaded in English')
  await evaluate(`document.querySelector('.adm-person-act button').click()`)
  await wait(`!!document.querySelector('.adm-edit input[type=radio]')`,'edit form of the Staff account')
  await evaluate(`[...document.querySelectorAll('.adm-edit input[type=radio]')][1].click()`)
  await evaluate(`document.querySelector('.adm-edit .adm-btn--solid').click()`)
  await wait(`!!document.querySelector('.adm-consequence[role=alert]')`,'held work shown')
  const heldText = await evaluate(`document.querySelector('.adm-consequence[role=alert]').innerText`)
  assert.ok(heldText.includes('Orders in hand (2): #101, #102') && heldText.includes('Production jobs in hand (1): #7') && !heldText.includes('Robots assigned'), heldText)
  assert.equal(await evaluate(`(${button('Apply anyway')}).disabled`),true,'Forcing needs a reason')
  await evaluate(`(()=>{const i=document.querySelector('.adm-edit input[maxlength="500"]');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,'Suspected leaked password');i.dispatchEvent(new Event('input',{bubbles:true}))})()`)
  await evaluate(`window.confirm=()=>false`); await click('Apply anyway'); await sleep(200)
  assert.equal(patches.length,1,'Declining the confirmation sends nothing')
  await evaluate(`window.confirm=()=>true`); await click('Apply anyway')
  await wait(`!!document.querySelector('.adm-note')`,'forced change saved')
  assert.deepEqual(patches,[{status:'LOCKED'},{status:'LOCKED',reason:'Suspected leaked password',force:true}])
  // ---- settings: an editor for every setting, and the run-time switches (2026-11-30) ----
  await command('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await go('/admin/settings')
  await wait(`document.querySelectorAll('[data-switch]').length===${switchRows.length}`,'every switch listed')
  // the backend names the group of each switch; one it added later lands under "Other"
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('[data-switch-group]')].map(g=>g.dataset.switchGroup+':'+g.querySelectorAll('[data-switch]').length)`),
    ['maintenance:2','ops:4','security:1','sms:3','carrier:1','payment:3','ai:1','other:1'])
  const text = async () => evaluate(`document.querySelector('.adm-app').innerText`)
  const all = await text()
  assert.ok(!/\b(st|rs|adm)\.[a-z_.]+/.test(all), 'No raw translation key on the page: ' + (all.match(/\b(st|rs|adm)\.[a-z_.]+/)||[''])[0])
  assert.ok(all.includes('something_added_later') && !all.includes('Tham số thêm sau'), 'A setting added later shows its key, not the Vietnamese label, in English')
  assert.equal(await evaluate(`document.querySelectorAll('.adm-json').length`),0,'No setting is left read-only')
  const setInput = (sel, value) => evaluate(`(()=>{const i=document.querySelector(${JSON.stringify(sel)});Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,${JSON.stringify(value)});i.dispatchEvent(new Event('input',{bubbles:true}))})()`)
  // a number of days added with the collection follow-up is edited like the others
  const daysInput = `input[aria-label="Cancel when the customer cannot be reached (days)"]`
  await wait(`!!document.querySelector(${JSON.stringify(daysInput)})`,'the follow-up days have an editor')
  assert.deepEqual(await evaluate(`(()=>{const i=document.querySelector(${JSON.stringify(daysInput)});return [i.min,i.max,i.value]})()`),['1','180','3'])
  await setInput(daysInput,'5'); await click('Save')
  await wait(`document.querySelector(${JSON.stringify(daysInput)}).value==='5' && !(${button('Save')})`,'days saved')
  assert.deepEqual(sent.at(-1),['PUT','/admin/settings/pickup_cancel_unreachable_days',{value:5}])
  // a choice is a dropdown of the backend's options
  assert.deepEqual(await evaluate(`[...document.querySelector('select[aria-label="Photo recovery for copy orders"]').options].map(o=>o.value)`),['v1','v2'])
  // a switch with no money behind it is changed by the click alone
  const row = (key) => `document.querySelector('[data-switch="${key}"]')`
  const before = sent.length
  await evaluate(`${row('background_jobs_enabled')}.querySelector('input[type=checkbox]').click()`)
  await wait(`${row('background_jobs_enabled')}.innerText.includes('changed by an Admin (Preview)')`,'plain switch saved')
  assert.deepEqual(sent.slice(before),[['PUT','/admin/runtime-switches/background_jobs_enabled',{value:true}]])
  assert.ok((await evaluate(`${row('background_jobs_enabled')}.innerText`)).includes('Server configuration: Off'))
  // a switch that touches paid messages: the click only opens the form; nothing is sent before reason and password
  await evaluate(`${row('sms_text_notifications_enabled')}.querySelector('input[type=checkbox]').click()`)
  await wait(`!!${row('sms_text_notifications_enabled')}.querySelector('.adm-sconfirm')`,'confirmation form')
  assert.equal(sent.length,before+1,'Nothing sent yet')
  const confirmBtn = `${row('sms_text_notifications_enabled')}.querySelector('.adm-sconfirm .adm-btn--solid')`
  assert.equal(await evaluate(`${confirmBtn}.disabled`),true,'Confirm waits for a reason and the password')
  await setInput('[data-switch="sms_text_notifications_enabled"] .adm-sconfirm input:not([type=password])','short')
  await setInput('[data-switch="sms_text_notifications_enabled"] .adm-sconfirm input[type=password]','wrong-password')
  assert.equal(await evaluate(`${confirmBtn}.disabled`),true,'A reason under 10 characters is not enough')
  await setInput('[data-switch="sms_text_notifications_enabled"] .adm-sconfirm input:not([type=password])','The SMS provider is set up')
  await evaluate(`${confirmBtn}.click()`)
  await wait(`!!${row('sms_text_notifications_enabled')}.querySelector('.adm-error')`,'wrong password refused')
  assert.equal(await evaluate(`${row('sms_text_notifications_enabled')}.querySelector('.adm-error').innerText`),'The password is not correct.')
  assert.ok(await evaluate(`!!${row('sms_text_notifications_enabled')}.querySelector('.adm-sconfirm')`),'The form stays open after a refusal')
  await setInput('[data-switch="sms_text_notifications_enabled"] .adm-sconfirm input[type=password]',PASSWORD)
  await evaluate(`${confirmBtn}.click()`)
  await wait(`!${row('sms_text_notifications_enabled')}.querySelector('.adm-sconfirm') && ${row('sms_text_notifications_enabled')}.querySelector('input[type=checkbox]').checked`,'sensitive switch saved')
  assert.deepEqual(sent.at(-1),['PUT','/admin/runtime-switches/sms_text_notifications_enabled',{value:true,reason:'The SMS provider is set up',password:PASSWORD}])
  // back to the server's value: the same form, then POST .../reset
  await evaluate(`[...${row('sms_text_notifications_enabled')}.querySelectorAll('button')].find(b=>b.textContent.trim()==='Back to the server\u2019s value'||b.textContent.trim()==="Back to the server's value").click()`)
  await wait(`!!${row('sms_text_notifications_enabled')}.querySelector('.adm-sconfirm')`,'reset form')
  await setInput('[data-switch="sms_text_notifications_enabled"] .adm-sconfirm input:not([type=password])','Turned on by mistake')
  await setInput('[data-switch="sms_text_notifications_enabled"] .adm-sconfirm input[type=password]',PASSWORD)
  await evaluate(`${confirmBtn}.click()`)
  await wait(`!${row('sms_text_notifications_enabled')}.querySelector('.adm-sconfirm') && !${row('sms_text_notifications_enabled')}.querySelector('input[type=checkbox]').checked`,'switch reset')
  assert.deepEqual(sent.at(-1),['POST','/admin/runtime-switches/sms_text_notifications_enabled/reset',{reason:'Turned on by mistake',password:PASSWORD}])
  // a mode the server has no keys for cannot be chosen, and the server's reason is shown
  assert.deepEqual(await evaluate(`[...${row('payment_mode')}.querySelector('select').options].map(o=>[o.value,o.disabled])`),[['mock',false],['sandbox',false],['live',true]])
  assert.ok((await evaluate(`${row('payment_mode')}.querySelector('[data-blocked=live]').innerText`)).includes('This server cannot run that choice'), 'the server\'s reason, in English')
  assert.equal(await evaluate(`${row('carrier_mode')}.querySelectorAll('[data-blocked]').length`),0)
  // choosing a mode asks first too, and Undo drops the choice without sending anything
  const n = sent.length
  await evaluate(`(()=>{const s=${row('payment_mode')}.querySelector('select');s.value='sandbox';s.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await wait(`!!${row('payment_mode')}.querySelector('.adm-sconfirm')`,'mode change asks first')
  await command('Emulation.setDeviceMetricsOverride',{width:390,height:1000,deviceScaleFactor:1,mobile:true}); await sleep(200)
  assert.ok(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'No overflow on a phone with the form open')
  await evaluate(`[...${row('payment_mode')}.querySelectorAll('.adm-sconfirm button')].at(-1).click()`)
  await wait(`!${row('payment_mode')}.querySelector('.adm-sconfirm') && ${row('payment_mode')}.querySelector('select').value==='mock'`,'choice dropped')
  assert.equal(sent.length,n,'Undo sends nothing')
  // a number switch: outside its range it cannot be saved; inside, Save sends the number
  await command('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  const tries = `${row('max_failed_logins')}.querySelector('input[type=number]')`
  assert.deepEqual(await evaluate(`[${tries}.min,${tries}.max,${tries}.value]`),['3','20','5'])
  assert.ok((await evaluate(`${row('max_failed_logins')}.innerText`)).includes('Server configuration: 5 times'))
  const rowButton = (key, text) => `[...${row(key)}.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(text)})`
  await setInput('[data-switch="max_failed_logins"] input[type=number]','2')
  await wait(`!!(${rowButton('max_failed_logins','Save')})`,'save offered')
  assert.equal(await evaluate(`(${rowButton('max_failed_logins','Save')}).disabled`),true,'2 is under the range')
  assert.ok((await evaluate(`${row('max_failed_logins')}.innerText`)).includes('From 3 to 20'))
  await setInput('[data-switch="max_failed_logins"] input[type=number]','8')
  await evaluate(`(${rowButton('max_failed_logins','Save')}).click()`)
  await wait(`${row('max_failed_logins')}.innerText.includes('changed by an Admin (Preview)')`,'number saved')
  assert.deepEqual(sent.at(-1),['PUT','/admin/runtime-switches/max_failed_logins',{value:8}])
  // system tools: the test e-mail says what the mail server did; clearing the counters asks first
  const tool = (name) => `document.querySelector('[data-tool="${name}"]')`
  await evaluate(`${tool('mail')}.querySelector('button').click()`)
  await wait(`${tool('mail')}.innerText.includes('only written to the log, not sent')`,'test mail on a server without SMTP')
  await evaluate(`window.confirm=()=>false`); await evaluate(`${tool('rate')}.querySelector('button').click()`); await sleep(200)
  assert.deepEqual(sent.at(-1),['POST','/admin/mail/test',{}],'declining sends nothing')
  await evaluate(`window.confirm=()=>true`); await evaluate(`${tool('rate')}.querySelector('button').click()`)
  await wait(`${tool('rate')}.innerText.includes('3 counters cleared.')`,'counters cleared')

  // ---- accounts: the lock by wrong passwords, the signed-in devices, the password (2026-11-30, second batch) ----
  await go('/admin/accounts')
  const person = (email) => `[...document.querySelectorAll('.adm-person')].find(p=>p.innerText.includes(${JSON.stringify(email)}))`
  const personButton = (email, text) => `[...${person(email)}.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(text)})`
  const press = async (email, text) => { await wait(`!!(${person(email)}) && !!(${personButton(email,text)}) && !(${personButton(email,text)}).disabled`,text); await evaluate(`(${personButton(email,text)}).click()`); await sleep(100) }
  await wait(`!!(${person('tech@example.test')})`,'the technician is listed')
  assert.ok((await evaluate(`${person('tech@example.test')}.innerText`)).includes('Sign-in locked until'),'the lock by wrong passwords is shown')
  assert.equal(await evaluate(`!!(${personButton('admin@example.test','Unlock sign-in')})`),false,'no unlock button on an account that is not locked')
  // the filter asks the backend for the locked accounts only
  await evaluate(`[...document.querySelectorAll('.adm-toolbar .adm-check input')][0].click()`)
  await wait(`document.querySelectorAll('.adm-person').length===1`,'only the locked account')
  await press('tech@example.test','Unlock sign-in')
  await wait(`document.body.innerText.includes('Sign-in unlocked for Lan Tech.')`,'unlocked')
  assert.deepEqual(sent.at(-1),['POST','/admin/accounts/19/unlock-login',{}])
  await evaluate(`[...document.querySelectorAll('.adm-toolbar .adm-check input')][0].click()`)
  await wait(`document.querySelectorAll('.adm-person').length===3 && !(${person('tech@example.test')}).innerText.includes('Sign-in locked until')`,'the lock is gone from the list')
  // the sign-in panel
  await press('tech@example.test','Edit')
  const panel = `document.querySelector('[data-signin="19"]')`
  await wait(`!!${panel} && ${panel}.innerText.includes('2 devices signed in')`,'sign-in panel')
  await press('tech@example.test','Show devices')
  await wait(`${panel}.innerText.includes('203.0.113.7 · Chrome on Windows')`,'devices listed')
  await evaluate(`window.confirm=()=>false`); await press('tech@example.test','Sign out of every device'); await sleep(200)
  assert.notEqual(sent.at(-1)[1],'/admin/accounts/19/sessions/revoke','declining signs nobody out')
  await evaluate(`window.confirm=()=>true`); await press('tech@example.test','Sign out of every device')
  await wait(`${panel}.innerText.includes('Signed out of 2 devices.') && ${panel}.innerText.includes('0 devices signed in')`,'signed out everywhere')
  assert.equal(await evaluate(`(${personButton('tech@example.test','Sign out of every device')}).disabled`),true,'nothing left to sign out')
  await press('tech@example.test','Send password reset e-mail')
  await wait(`${panel}.innerText.includes('The password reset e-mail was sent to tech@example.test.')`,'reset mail sent')
  await press('tech@example.test','Send password reset e-mail')
  await wait(`${panel}.innerText.includes('A password reset e-mail was just sent to this account.')`,'the wait between two mails is said in the page language')
  // a new password: the Admin's own password and a reason first
  await press('tech@example.test','Set a new password')
  const pw = (i) => `[data-signin="19"] .adm-sconfirm label:nth-of-type(${i}) input`
  const confirmPw = `${panel}.querySelector('.adm-sconfirm .adm-btn--solid')`
  await setInput(pw(1),'Fresh-pass-2026'); await setInput(pw(2),'short'); await setInput(pw(3),'not-mine')
  assert.equal(await evaluate(`${confirmPw}.disabled`),true,'a reason under 10 characters is not enough')
  await setInput(pw(2),'Forgot the password')
  await evaluate(`${confirmPw}.click()`)
  await wait(`${panel}.innerText.includes('The password is not correct.') && !!${panel}.querySelector('.adm-sconfirm')`,'wrong Admin password refused, form kept')
  await setInput(pw(3),PASSWORD)
  await evaluate(`${confirmPw}.click()`)
  await wait(`${panel}.innerText.includes('The new password is set.') && !${panel}.querySelector('.adm-sconfirm')`,'password set')
  assert.deepEqual(sent.at(-1),['POST','/admin/accounts/19/password',{new_password:'Fresh-pass-2026',password:PASSWORD,reason:'Forgot the password'}])
  // the name of an internal account is corrected with the usual Save; a customer-style account has no such fields
  await setInput('.adm-person:has([data-signin="19"]) .adm-edit input[maxlength="150"]','Lan Technician')
  await press('tech@example.test','Save')
  await wait(`document.body.innerText.includes('Lan Technician')`,'name saved')
  assert.deepEqual(sent.at(-1),['PATCH','/admin/accounts/19',{full_name:'Lan Technician'}])
  await command('Emulation.setDeviceMetricsOverride',{width:390,height:1000,deviceScaleFactor:1,mobile:true}); await sleep(200)
  await press('tech@example.test','Edit'); await press('tech@example.test','Set a new password')
  assert.ok(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'No overflow on a phone with the sign-in panel and its form open')
  // ---- third batch: a text switch, announcements, and what maintenance looks like (2026-11-30) ----
  await command('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await go('/admin/settings')
  await wait(`!!${row('maintenance_message')}`,'maintenance switches listed')
  assert.ok((await evaluate(`${row('maintenance_message')}.innerText`)).includes('Server configuration: not set'))
  assert.deepEqual(await evaluate(`[...${row('maintenance_mode')}.querySelector('select').options].map(o=>o.textContent)`),['Off','Keep customers out','Keep everyone out but Admins'])
  await setInput('[data-switch="maintenance_message"] input[type=text]','  Back at 10 pm ')
  await evaluate(`(${rowButton('maintenance_message','Save')}).click()`)
  await wait(`${row('maintenance_message')}.innerText.includes('changed by an Admin (Preview)')`,'text switch saved')
  assert.deepEqual(sent.at(-1),['PUT','/admin/runtime-switches/maintenance_message',{value:'Back at 10 pm'}])
  // a model name is a paid choice: it asks first; the line under it says the server has no key for this provider
  assert.ok((await evaluate(`${row('gemini_model')}.querySelector('[data-note]').innerText`)).includes('The server has no key for this provider'), 'the key note, in English')
  const before3 = sent.length
  await setInput('[data-switch="gemini_model"] input[type=text]','gemini-test-1')
  await evaluate(`(${rowButton('gemini_model','Save')}).click()`)
  await wait(`!!${row('gemini_model')}.querySelector('.adm-sconfirm')`,'a model change asks for reason and password')
  assert.equal(sent.length,before3,'nothing sent before the confirmation')
  // the dashboard says first that maintenance is on
  state.maintenance='all'; await go('/admin')
  await wait(`document.body.innerText.includes('Maintenance is on: only Admins can use the system')`,'maintenance on the dashboard')
  state.maintenance='off'
  // announcements: roles with their numbers, the Admin's password, a question with the number of recipients
  await evaluate(`[...document.querySelectorAll('.staff-nav a')].find(a=>a.textContent.includes('Announcements')).click()`)
  await wait(`location.pathname==='/admin/announcements' && document.body.innerText.includes('Customer (12)')`,'announcement form')
  assert.ok((await evaluate(`document.body.innerText`)).includes('No announcement was sent yet.'))
  const sendBtn = `[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='Send announcement')`
  await setInput('form.adm-edit input[maxlength="150"]','Workshop closed')
  await evaluate(`(()=>{const i=document.querySelector('form.adm-edit textarea');Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(i,'Closed from 30 April to 1 May.');i.dispatchEvent(new Event('input',{bubbles:true}))})()`)
  assert.equal(await evaluate(`(${sendBtn}).disabled`),true,'needs a role and the password')
  await evaluate(`[...document.querySelectorAll('form.adm-edit .adm-checks input')].filter((_,i)=>i<2).forEach(i=>i.click())`)
  await wait(`document.body.innerText.includes('It will go to 15 accounts.')`,'number of recipients')
  await setInput('form.adm-edit input[type=password]','not-mine')
  await evaluate(`window.asked=[];window.confirm=(q)=>{window.asked.push(q);return false}`); await evaluate(`(${sendBtn}).click()`); await sleep(200)
  assert.ok(await evaluate(`window.asked[0].includes('15 accounts (Customer, Staff)')`),'the question names how many and who')
  assert.notEqual(sent.at(-1)[1],'/admin/announcements','declining sends nothing')
  await evaluate(`window.confirm=()=>true`); await evaluate(`(${sendBtn}).click()`)
  await wait(`document.body.innerText.includes('The password is not correct.')`,'wrong password refused')
  await setInput('form.adm-edit input[type=password]',PASSWORD)
  await evaluate(`(${sendBtn}).click()`)
  await wait(`document.body.innerText.includes('Sent to 15 accounts.') && !!document.querySelector('[data-announcement]')`,'announcement sent and listed')
  assert.deepEqual(sent.at(-1),['POST','/admin/announcements',{title:'Workshop closed',body:'Closed from 30 April to 1 May.',roles:['CUSTOMER','STAFF'],email:false,password:PASSWORD}])
  assert.ok((await evaluate(`document.querySelector('[data-announcement]').innerText`)).includes('sent to Customer, Staff · 15 accounts'))
  await command('Emulation.setDeviceMetricsOverride',{width:390,height:1000,deviceScaleFactor:1,mobile:true}); await sleep(200)
  assert.ok(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'No overflow on a phone on the announcements page')
  // what an account that is kept out sees on any page: the notice over everything, with the Admin's words, and a way out
  state.blocked=true
  await command('Page.navigate',{url:`http://127.0.0.1:${port}/admin/accounts`})
  await wait(`!!document.querySelector('.mt-screen')`,'maintenance notice')
  const notice3 = await evaluate(`document.querySelector('.mt-screen').innerText`)
  assert.ok(notice3.includes('The system is under maintenance') && notice3.includes('Back at 10 pm') && notice3.includes('Try again'), notice3)
  assert.ok(await evaluate(`(()=>{const r=document.querySelector('.mt-screen').getBoundingClientRect();return r.width>=innerWidth-1&&r.height>=innerHeight-1})()`),'the notice covers the page')
  await evaluate(`[...document.querySelectorAll('.mt-screen button')].find(b=>b.textContent.trim()==='Sign out').click()`)
  await wait(`!document.querySelector('.mt-screen') && !localStorage.getItem('aivhrs-auth')`,'signing out stays possible')
  state.blocked=false
  assert.deepEqual(errors,[])
  console.log('PASS: third batch: text switch saved, a model change asks first, maintenance on the dashboard, announcement (roles with counts, password, question, list), maintenance notice for an account kept out.')
  console.log('PASS: accounts: lock by wrong passwords shown, filtered and lifted; devices listed and signed out; reset e-mail; new password (reason + own password); name of an internal account. Settings: number switch, backend groups, test e-mail, rate-limit counters.')
  console.log('PASS: settings page: an editor for every setting (backend type, range, choices; key for a later setting in English), run-time switches (plain click; reason + password for sensitive ones, wrong password, reset, unavailable mode with the server reason, undo).')
  console.log('PASS: widget navigation and back links; dropdown pointer/keyboard selection, Escape, focus, viewport positioning, disabled self role; locking an account that holds work (list, forced with a reason); light/dark, vi/ja, desktop/mobile. API fixture isolation.')

} finally {
  ws?.close(); browser?.kill(); server.closeAllConnections(); server.close()
}
