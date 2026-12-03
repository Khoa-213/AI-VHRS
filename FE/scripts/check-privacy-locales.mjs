// Run the actual FE translation functions against the published Vietnamese API text. No backend needed.
import assert from 'node:assert/strict'
import { readFile, mkdtemp, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'
import { aiPolicy, orderPolicy, orderPolicy11 } from './privacy-fixture.mjs'

const scratch = await mkdtemp(join(tmpdir(), 'vhrs-privacy-locales-'))
for (const [input, output] of [['i18n/privacySource', 'privacySource'], ['i18n/en', 'en'], ['i18n/vi', 'vi'], ['i18n/ja', 'ja'], ['utils/privacy', 'privacy']]) {
  const source = await readFile(new URL(`../src/${input}.ts`, import.meta.url), 'utf8')
  const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText
    .replace(/(['"])(?:\.\.\/i18n\/|\.\/)privacySource\1/g, "'./privacySource.mjs'")
  await writeFile(join(scratch, `${output}.mjs`), compiled)
}
const load = (file) => import(pathToFileURL(join(scratch, `${file}.mjs`)))
const { localizeAiPolicy, localizeOrderPolicy } = await load('privacy')
const dictionaries = { en: (await load('en')).en, vi: (await load('vi')).vi, ja: (await load('ja')).ja }
const translator = (language) => (key, values = {}) => {
  let result = dictionaries[language][key]
  assert.equal(typeof result, 'string', `${language}: missing ${key}`)
  for (const [name, value] of Object.entries(values)) result = result.replaceAll(`{${name}}`, String(value))
  return result
}
const asClientPolicy = (raw) => ({ ...raw, retentionDays: raw.retention_days })
for (const language of ['en', 'vi', 'ja']) {
  const t = translator(language)
  for (const days of [30, 90, 180]) {
    for (const providers of [[], ['OpenAI (ChatGPT)'], ['Anthropic (Claude)', 'Google (Gemini)']]) {
      const raw = aiPolicy({ days, providers })
      const input = asClientPolicy(raw)
      const before = structuredClone(input)
      const result = localizeAiPolicy(input, language, t)
      assert.deepEqual(input, before, 'do not mutate the API data')
      assert.equal(result.language, language)
      assert.equal(result.version, raw.version, 'consent version is unchanged')
      assert.equal(result.sections.length, 7)
      assert.equal(result.title, t('oa.policy.document.title'))
      assert.equal(result.body, t('oa.policy.document.body', { days, providers: providers.join(', ') || t('oa.policy.noProviders') }))
      assert.ok(result.body.includes(String(days)))
      assert.doesNotMatch(result.body, /\{(?:days|providers)\}/)
      if (language !== 'vi') assert.doesNotMatch(result.body, /Quý khách|Nhà cung cấp|đơn hàng/)
    }
  }
  const order = localizeOrderPolicy(orderPolicy, language, t)
  assert.equal(order.version, orderPolicy.version)
  assert.equal(order.body, t('ov.policy.document.body'))
  assert.equal(order.title, t('ov.policy.document.title'))
  // 1.1 (2026-12-03): clauses 8 and 9 on the AI check of photos
  const order11 = localizeOrderPolicy(orderPolicy11, language, t)
  assert.equal(order11.version, '1.1')
  assert.equal(order11.body, t('ov.policy.document.body11'))
  assert.ok(order11.body.startsWith(t('ov.policy.document.body')), `${language}: 1.1 keeps clauses 1 to 7`)
  assert.match(order11.body, /\n8\. [^\n]+\n9\. /, `${language}: clauses 8 and 9`)
  if (language !== 'vi') assert.doesNotMatch(order11.body, /Kiểm tra ảnh bằng AI|nhân viên xưởng/)
}
const input = asClientPolicy(aiPolicy())
assert.throws(() => localizeAiPolicy({ ...input, body: input.body + '\nChanged policy' }, 'en', translator('en')), /err.policyTranslation/)
assert.throws(() => localizeOrderPolicy({ ...orderPolicy, body: 'New policy' }, 'ja', translator('ja')), /err.policyTranslation/)
assert.equal(localizeAiPolicy({ ...input, version: 'AI-2.0' }, 'en', translator('en')).version, 'AI-2.0')
assert.equal(localizeOrderPolicy({ ...orderPolicy, body: orderPolicy.body.replaceAll('\n', '\r\n') }, 'en', translator('en')).body, dictionaries.en['ov.policy.document.body'])
console.log('PASS: full AI and order policies (1.0 and 1.1) in vi/en/ja, all seven sections, dynamic retention and providers, unchanged consent version, and no stale translations.')
