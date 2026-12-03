// The API's published Vietnamese policy, shared by the browser checks.
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../src/i18n/privacySource.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } })
const text = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

export const aiPolicy = ({ days = 90, providers = ['Anthropic (Claude)', 'Google (Gemini)'] } = {}) => {
  const body = text.AI_POLICY_BODY.replace('{days}', String(days)).replace('{providers}', providers.join(', ') || 'chưa có nhà cung cấp nào được bật (trợ lý AI đang tắt)')
  return { title: text.AI_POLICY_TITLE, version: 'AI-1.0', body,
    sections: body.split(/\n\s*\n(?=\d+\. )/).map((block) => {
      const [title, ...paragraphs] = block.split('\n')
      return { title, body: paragraphs.join('\n').trim() }
    }), providers, retention_days: days, retention_enforced: false, is_draft: false }
}

export const orderPolicy = { title: text.ORDER_POLICY_TITLE, body: text.ORDER_POLICY_BODY, version: '1.0' }
export const orderPolicy11 = { title: text.ORDER_POLICY_TITLE, body: text.ORDER_POLICY_BODY_V11, version: '1.1' }
