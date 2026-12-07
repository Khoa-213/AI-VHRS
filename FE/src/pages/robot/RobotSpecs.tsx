import fr3Arm from '../../assets/fr3-arm.png'
import { ORDER_HREF } from '../../constants'
import { useT } from '../../i18n'
import { useReveal } from '../../hooks/useReveal'
import Header from '../landing/components/Header'
import SiteFooter from '../../components/layout/SiteFooter'
import '../landing/landing.css'
import '../landing/landing-redesign.css'
import './robot.css'

/*
 * The robot's spec page (`/robot`, owner 2026-12-07: "Robot specs" in the top bar opens it, "Features" scrolls to the FR3 on
 * the home page). Look: the MachinaFusion reference in `assets/HUONG_DAN_THIET_KE_MAU_CHO_CLAUDE_FR3.md` (an editorial
 * line, still (owner 2026-12-07: no scroll motion), a dark panel with the arm, big figures over thin rules with pale capsules). Every figure comes
 * from FAIRINO's official FR3 page, https://www.fairino.com/FR/5.html, read on 2026-12-07. Nothing here is invented: a field
 * the page does not give is left out. Numbers and units are language-neutral and stay as written.
 */

const SOURCE = 'https://www.fairino.com/FR/5.html'
/** Brand and address: left as written in every language (AGENTS.md exceptions). */
const NAME = 'FAIRINO FR3'
const MODEL = 'FR3'
const SOURCE_LABEL = 'fairino.com/FR/5.html'

/** The headline figures: value, the share of its capsule that fills, the label. */
const STATS = [
  { value: '3 kg', fill: 0.6, key: 'fr3.stat.payload' },
  { value: '622 mm', fill: 0.78, key: 'fr3.stat.reach' },
  { value: '±0.02 mm', fill: 0.94, key: 'fr3.stat.repeat' },
  { value: '1 m/s', fill: 0.5, key: 'fr3.stat.speed' },
] as const

/** Each joint's working range (degrees, as a span out of 360 for the capsule) and its maximum speed. */
const JOINTS = [
  { key: 'fr3.j.base', range: '±175°', span: 350, speed: '±180°/s' },
  { key: 'fr3.j.shoulder', range: '+85° / −265°', span: 350, speed: '±180°/s', note: 'fr3.j.mirror' },
  { key: 'fr3.j.elbow', range: '±150°', span: 300, speed: '±180°/s' },
  { key: 'fr3.j.wrist1', range: '+85° / −265°', span: 350, speed: '±180°/s', note: 'fr3.j.mirror' },
  { key: 'fr3.j.wrist2', range: '±175°', span: 350, speed: '±180°/s' },
  { key: 'fr3.j.wrist3', range: '±175°', span: 350, speed: '±180°/s', note: 'fr3.j.opt360' },
] as const

/** The full sheet. A row's value is either written as is (`v`) or a translated phrase (`t`). */
type Row = { k: string; v?: string; t?: string }
const SHEET: Array<{ title: string; rows: Row[] }> = [
  { title: 'fr3.g.arm', rows: [
    { k: 'fr3.k.payload', t: 'fr3.v.payload' },
    { k: 'fr3.k.reach', v: '622 mm' },
    { k: 'fr3.k.dof', t: 'fr3.v.dof' },
    { k: 'fr3.k.repeat', v: '±0.02 mm (ISO 9283)' },
    { k: 'fr3.k.tcp', v: '1 m/s' },
    { k: 'fr3.k.ip', t: 'fr3.v.ip' },
    { k: 'fr3.k.noise', v: '< 65 dB' },
    { k: 'fr3.k.mount', t: 'fr3.v.mount' },
    { k: 'fr3.k.footprint', v: '128 mm' },
    { k: 'fr3.k.weight', t: 'fr3.v.weight' },
    { k: 'fr3.k.temp', v: '0–45 °C' },
    { k: 'fr3.k.humidity', t: 'fr3.v.humidity' },
    { k: 'fr3.k.material', t: 'fr3.v.material' },
    { k: 'fr3.k.hmi', t: 'fr3.v.hmi' },
  ] },
  { title: 'fr3.g.tool', rows: [
    { k: 'fr3.k.io', v: 'DI 2 · DO 2 · AI 1 · AO 1' },
    { k: 'fr3.k.pulse', v: '2' },
    { k: 'fr3.k.toolPower', v: '24 V / 1.5 A' },
  ] },
  { title: 'fr3.g.box', rows: [
    { k: 'fr3.k.model', v: 'DC / AC MINI Controller 2 kW' },
    { k: 'fr3.k.io', v: 'DI 16 · DO 16 · AI 2 · AO 2' },
    { k: 'fr3.k.pulse', v: '2' },
    { k: 'fr3.k.ioPower', v: '24 V / 1.5 A' },
    { k: 'fr3.k.comm', v: 'I/O, TCP/IP, Modbus TCP/RTU' },
    { k: 'fr3.k.commOpt', v: 'CC-Link, Profinet, EtherNet/IP, EtherCAT' },
    { k: 'fr3.k.sdk', v: 'C#, C++, Python, ROS, ROS 2' },
    { k: 'fr3.k.size', t: 'fr3.v.size' },
    { k: 'fr3.k.boxWeight', t: 'fr3.v.boxWeight' },
    { k: 'fr3.k.supply', v: '30–60 VDC' },
    { k: 'fr3.k.output', v: '48 VDC / 42 A max' },
    { k: 'fr3.k.ip', v: 'IP54' },
  ] },
]

/** Labels on the arm's picture: where each part sits on the image (percent of its box), the side the label goes, the figure. */
const CALLOUTS = [
  { key: 'fr3.g.tool', x: 92, y: 8, side: 'r', value: '24 V / 1.5 A' },
  { key: 'fr3.j.elbow', x: 46, y: 30, side: 'l', value: '±150°', len: 250 },
  { key: 'fr3.j.shoulder', x: 87, y: 67, side: 'r', value: '+85° / −265°' },
  { key: 'fr3.j.base', x: 49, y: 86, side: 'l', value: '±175°', len: 130 },
] as const

/** Four quick figures beside the arm. */
const FACTS: Array<{ key: string; t?: string; v?: string }> = [
  { key: 'fr3.k.dof', t: 'fr3.v.dof' },
  { key: 'fr3.k.weight', v: '≈15 kg' },
  { key: 'fr3.k.ip', v: 'IP54' },
  { key: 'fr3.k.noise', v: '< 65 dB' },
]

const FEATURES = ['fr3.f.ethercat', 'fr3.f.torque', 'fr3.f.drag', 'fr3.f.graphic', 'fr3.f.ros', 'fr3.f.mirror'] as const

export default function RobotSpecs() {
  const t = useT()
  const stats = useReveal<HTMLDivElement>()
  const joints = useReveal<HTMLDivElement>()
  return (
    <div className="lp-root fr3">
      <Header current="specs" />
      <main>
        <section className="fr3-hero" id="top">
          <p className="fr3-eyebrow">{t('fr3.eyebrow')}</p>
          <h1 className="fr3-line">
            <span>{NAME}</span> <span className="fr3-line-dim">{t('fr3.run')}</span>
          </h1>
          <div className="fr3-hero-foot">
            <p className="fr3-lede">{t('fr3.lede')}</p>
            <div className="fr3-chips">
              <span className="fr3-chip">3 kg</span>
              <span className="fr3-chip fr3-chip--on">622 mm</span>
              <span className="fr3-chip">±0.02 mm</span>
            </div>
            <a className="fr3-source" href={SOURCE} target="_blank" rel="noopener noreferrer">{t('fr3.source')}</a>
          </div>
        </section>

        <section className="fr3-dark">
          <div className="fr3-stage">
            <span className="fr3-stage-ring" aria-hidden="true" />
            <span className="fr3-stage-floor" aria-hidden="true" />
            <div className="fr3-figure">
              <img className="fr3-dark-arm" src={fr3Arm} alt={t('lp.robotAlt')} />
              {CALLOUTS.map((c) => (
                <span key={c.key} className={`fr3-call fr3-call--${c.side}`} style={{ left: `${c.x}%`, top: `${c.y}%`, ['--len' as string]: 'len' in c ? `${c.len}px` : undefined }}>
                  <i aria-hidden="true" />
                  <span><b>{t(c.key)}</b>{c.value}</span>
                </span>
              ))}
            </div>
            {/* On a phone the labels would leave the panel: the dots stay on the arm, the labels sit under it. */}
            <ul className="fr3-call-list">
              {CALLOUTS.map((c) => <li key={c.key}><b>{t(c.key)}</b> {c.value}</li>)}
            </ul>
          </div>
          <div className="fr3-dark-copy">
            <p className="fr3-eyebrow">{NAME}</p>
            <h2>{t('fr3.dark.label')}</h2>
            <p>{t('fr3.dark.copy')}</p>
            <dl className="fr3-facts">
              {FACTS.map((f) => (
                <div key={f.key}><dt>{t(f.key)}</dt><dd>{f.t ? t(f.t) : f.v}</dd></div>
              ))}
            </dl>
          </div>
        </section>

        <section className="fr3-block">
          <div ref={stats.ref} className="fr3-stats" data-on={stats.seen || undefined}>
            {STATS.map((s) => (
              <div key={s.key} className="fr3-stat">
                <div className="fr3-stat-num">
                  <b>{s.value}</b>
                  <span>{t(s.key)}</span>
                </div>
                <span className="fr3-stat-dot" aria-hidden="true" />
                <span className="fr3-capsule" aria-hidden="true" style={{ ['--fill' as string]: s.fill }}><i /></span>
              </div>
            ))}
          </div>
        </section>

        <section className="fr3-block">
          <header className="fr3-head">
            <p className="fr3-eyebrow">{t('fr3.joints.label')}</p>
            <h2>{t('fr3.joints.title')} <span className="fr3-dim">{t('fr3.joints.sub')}</span></h2>
          </header>
          <div ref={joints.ref} className="fr3-joints" data-on={joints.seen || undefined} role="table" aria-label={t('fr3.joints.title')}>
            <div className="fr3-joint fr3-joint--head" role="row">
              <span role="columnheader">{t('fr3.joints.joint')}</span>
              <span role="columnheader">{t('fr3.joints.range')}</span>
              <span role="columnheader" className="fr3-joint-bar-h" />
              <span role="columnheader">{t('fr3.joints.speed')}</span>
            </div>
            {JOINTS.map((j, i) => (
              <div key={j.key} className="fr3-joint" role="row">
                <span role="cell"><b>J{i + 1}</b> {t(j.key)}</span>
                <span role="cell">{j.range}{'note' in j && <em>{t(j.note)}</em>}</span>
                <span role="cell" className="fr3-joint-bar" aria-hidden="true" style={{ ['--span' as string]: j.span / 360, ['--i' as string]: i }}><i /></span>
                <span role="cell">{j.speed}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="fr3-block">
          <header className="fr3-head">
            <p className="fr3-eyebrow">{t('fr3.sheet.label')}</p>
            <h2>{t('fr3.sheet.label')}<br />{MODEL}</h2>
          </header>
          <div className="fr3-sheet">
            {SHEET.map((g) => (
              <div key={g.title} className="fr3-group">
                <h3>{t(g.title)}</h3>
                <dl>
                  {g.rows.map((r) => (
                    <div key={r.k + (r.v ?? r.t)} className="fr3-row">
                      <dt>{t(r.k)}</dt>
                      <dd>{r.t ? t(r.t) : r.v}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        </section>

        <section className="fr3-block fr3-feat">
          <header className="fr3-head">
            <p className="fr3-eyebrow">{t('fr3.feat.label')}</p>
            <h2>{t('fr3.feat.title')}</h2>
          </header>
          <ul className="fr3-feat-list">
            {FEATURES.map((f, i) => (
              <li key={f}><span className="fr3-feat-num">{String(i + 1).padStart(2, '0')}</span>{t(f)}</li>
            ))}
          </ul>
          <div className="fr3-end">
            <p className="fr3-note">
              {t('fr3.note')} <a href={SOURCE} target="_blank" rel="noopener noreferrer">{SOURCE_LABEL}</a>
            </p>
            <div className="fr3-actions">
              <a className="lp-chip" href={SOURCE} target="_blank" rel="noopener noreferrer">{t('fr3.back')}</a>
              <a className="lp-chip lp-chip--solid" href={ORDER_HREF}>{t('nav.startWriting')}</a>
            </div>
          </div>
        </section>
      </main>
      <SiteFooter framed />
    </div>
  )
}
