import { useState } from 'react'
import { navigate, useSearch } from '../../router/router'
import Shell from '../../components/ws/Shell'
import { useAsync } from '../../hooks/useAsync'
import { useT, useTn } from '../../i18n'
import { adminRobots, adminTemplates, createRobot, createTemplate, deleteTemplate, patchRobot, patchTemplate, PEN_CATEGORIES, TEMPLATE_KINDS, templateFonts, type AdminRobot, type FontOption, type PenCategory } from '../../services/manage'
import { ErrorLine, useRun } from './catalogKit'
import Materials from './Materials'
import Stock from './Stock'
import StyleReview from './StyleReview'

const TABS = ['materials', 'stock', 'templates', 'styles', 'robots'] as const
type Tab = (typeof TABS)[number]

/** Manager only: the catalog the customer chooses from, its stock, the writing templates, and the robots. */
export default function Catalog() {
  const t = useT()
  // The tab is in the address (`?tab=stock&item=PAPER:3`), so other screens can open the stock of one item.
  const search = new URLSearchParams(useSearch())
  const asked = search.get('tab') as Tab | null
  const tab: Tab = asked && (TABS as readonly string[]).includes(asked) ? asked : 'materials'
  const item = search.get('item')
  const setTab = (x: Tab) => navigate(`/staff/catalog${x === 'materials' ? '' : `?tab=${x}`}`, { replace: true })
  return (
    <Shell area="manager" active="catalog" title={t('mg.title')} lede={t('mg.lede')}>
      <div className="wk-page mg">
        <div className="wk-tabs" role="tablist">
          {TABS.map((x) => (
            <button key={x} role="tab" aria-selected={tab === x} className={tab === x ? 'on' : ''} onClick={() => setTab(x)}>{t(`mg.tab.${x}`)}</button>
          ))}
        </div>
        {tab === 'materials' && <Materials />}
        {tab === 'stock' && <Stock key={item ?? ''} focus={item} />}
        {tab === 'templates' && <Templates />}
        {tab === 'styles' && <StyleReview />}
        {tab === 'robots' && <Robots />}
      </div>
    </Shell>
  )
}

// ---------- templates ----------

function Templates() {
  const t = useT()
  const tn = useTn()
  const list = useAsync(adminTemplates, [], undefined, { cache: 'mgr-templates' })
  const { busy, err, run } = useRun(() => void list.reload())
  const fonts = useAsync(templateFonts, [], undefined, { cache: 'mgr-template-fonts' })
  const [form, setForm] = useState({ name: '', kind: 'SINGLE_LINE_FONT', font: '' })
  // the built-in single-line fonts are worded (mg.font.<name>); a font file shows its file name
  const fontLabel = (f: FontOption) => {
    const base = f.source === 'hershey' ? t(`mg.font.${f.name}` as 'mg.font.futural') : f.name
    return f.usedBy ? t('mg.fontUsed', { name: base, n: f.usedBy }) : base
  }
  const pickFont = (uri: string) => {
    const f = (fonts.data ?? []).find((x) => x.fontUri === uri)
    setForm({ ...form, font: uri, kind: f?.kind ?? form.kind })
  }
  return (
    <section className="wk-block">
      <ErrorLine err={err} />
      <details className="wk-lines">
        <summary>{t('mg.add')}</summary>
        <div className="wk-form">
          <label className="vh-label wk-grow">{t('mg.name')}<input className="vh-input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label className="vh-label">{t('mg.kind')}
            <select className="vh-select" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{TEMPLATE_KINDS.map((k) => <option key={k} value={k}>{t(`tpl.${k}`)}</option>)}</select>
          </label>
          <label className="vh-label wk-grow">{t('mg.fontUri')}
            <select className="vh-select" value={form.font} onChange={(e) => pickFont(e.target.value)}>
              <option value="">{t('mg.fontPick')}</option>
              {(['hershey', 'outline'] as const).map((src) => {
                const group = (fonts.data ?? []).filter((f) => f.source === src)
                return group.length ? (
                  <optgroup key={src} label={t(`mg.fontGroup.${src}`)}>
                    {group.map((f) => <option key={f.fontUri} value={f.fontUri}>{fontLabel(f)}</option>)}
                  </optgroup>
                ) : null
              })}
            </select>
          </label>
          <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy || !form.name || !form.font} onClick={() => void run(() => createTemplate({ name: form.name, kind: form.kind, font_uri: form.font })).then((ok) => ok && setForm({ name: '', kind: 'SINGLE_LINE_FONT', font: '' }))}>{t('mg.create')}</button>
        </div>
        <p className="sd-sub">{t('mg.fontHint')}</p>
      </details>
      <ul className="mg-rows">
        {(list.data ?? []).map((x) => (
          <li key={x.id} className={x.active ? '' : 'off'}>
            <div className="mg-row">
              <span className="mg-name"><b>{tn(x.name)}</b><small>{x.code} · {t(`tpl.${x.kind}`)} · {x.fontUri}</small></span>
              <label className="wk-check"><input type="checkbox" checked={x.active} disabled={busy} onChange={(e) => void run(() => patchTemplate(x.id, { is_active: e.target.checked }))} /> {t('mg.active')}</label>
              <button className="vh-link mt-del" disabled={busy} onClick={() => { if (window.confirm(t('mg.delAsk', { name: x.name }))) void run(() => deleteTemplate(x.id)) }}>{t('mg.del')}</button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

// ---------- robots ----------

const ROBOT_STATUS: AdminRobot['status'][] = ['AVAILABLE', 'MAINTENANCE', 'BROKEN']

function Robots() {
  const t = useT()
  const list = useAsync(adminRobots, [], undefined, { cache: 'mgr-robots' })
  const { busy, err, run } = useRun(() => void list.reload())
  const [form, setForm] = useState({ station: '' })
  const [moved, setMoved] = useState<{ code: string; jobs: number[] } | null>(null)
  const toggleCat = (r: AdminRobot, c: PenCategory) => {
    const has = r.penCategories.includes(c)
    return run(() => patchRobot(r.id, { supported_pen_categories: has ? r.penCategories.filter((x) => x !== c) : [...r.penCategories, c] }))
  }
  return (
    <section className="wk-block">
      <ErrorLine err={err} />
      {moved && !!moved.jobs.length && <p className="wk-warn" role="status">{t('mg.robotJobs', { code: moved.code, n: moved.jobs.length })}</p>}
      <details className="wk-lines">
        <summary>{t('mg.add')}</summary>
        <div className="wk-form">
          <label className="vh-label wk-grow">{t('mg.station')}<input className="vh-input" value={form.station} maxLength={50} onChange={(e) => setForm({ ...form, station: e.target.value })} /></label>
          <button className="vh-btn vh-btn--primary vh-btn--md" disabled={busy} onClick={() => void run(() => createRobot({ station: form.station || null })).then((ok) => ok && setForm({ station: '' }))}>{t('mg.create')}</button>
        </div>
      </details>
      <ul className="mg-rows">
        {(list.data ?? []).map((r) => (
          <li key={r.id}>
            <div className="mg-row">
              <span className="mg-name"><b>{r.code}</b><small>{r.type}{r.station ? ` · ${r.station}` : ''}{r.simulated ? ` · ${t('wk.simulated')}` : ''}</small></span>
              <label className="mg-inline">{t('mg.status')}
                <select
                  className="vh-select"
                  value={r.status}
                  disabled={busy || r.status === 'BUSY'}
                  onChange={(e) => void run(async () => {
                    const res = await patchRobot(r.id, { status: e.target.value as AdminRobot['status'] })
                    setMoved({ code: res.code, jobs: res.affectedJobs })
                  })}
                >
                  {(r.status === 'BUSY' ? [...ROBOT_STATUS, 'BUSY' as const] : ROBOT_STATUS).map((s) => <option key={s} value={s} disabled={s === 'BUSY'}>{t(`rs.${s}`)}</option>)}
                </select>
              </label>
            </div>
            <div className="mg-cats" role="group" aria-label={t('mg.penCats')}>
              <span className="sd-sub">{t('mg.penCats')}{r.penCategories.length ? '' : ` (${t('mg.anyPen')})`}</span>
              {PEN_CATEGORIES.map((c) => (
                <label key={c} className="wk-check"><input type="checkbox" checked={r.penCategories.includes(c)} disabled={busy} onChange={() => void toggleCat(r, c)} /> {t(`pen.${c}`)}</label>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
