import { useEffect, useState } from 'react'
import { useT } from '../../i18n'

/**
 * A small bar while the backend draws the sketch from the photos (owner 2026-12-09: "so that people know how far it has
 * got"). `POST /orders/{id}/sketch/generate` is one request that answers at the end and reports nothing on the way, so the
 * step named here is an ESTIMATE from the time passed, and the text says "estimated".
 *
 * The steps say that the system is at work, never HOW (owner 2026-12-20: the customer is not told what the system does
 * with the photo, and the bar once said "the AI is looking at the paper" for a photo the AI never saw). Who is at it, the
 * system alone or with the AI, is the label above the panel (`RestoreHow`), not this bar. The restoration takes seconds.
 * The bar slows down as it goes and never reaches the end by itself: the sketch arriving ends it.
 */
const STEPS = [
  { from: 0, key: 'co.restore.step.image' },
  { from: 4, key: 'co.restore.step.make' },
  { from: 12, key: 'co.restore.step.finish' },
] as const
const LONG_AFTER_S = 60
const EASE_S = 10

/** `redraw`: the restoration is there and is only drawn again after a change (paper, rotation, crop): one line, no steps. */
export function RestoreProgress({ redraw = false }: { redraw?: boolean }) {
  const t = useT()
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const started = Date.now()
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000)
    return () => window.clearInterval(timer)
  }, [])

  const steps = STEPS
  let step = 0
  steps.forEach((s, i) => {
    if (seconds >= s.from) step = i
  })
  const pct = Math.round(95 * (1 - Math.exp(-seconds / EASE_S)))
  const time = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`

  return (
    <div className="co-progress" role="status">
      <div className="co-progress-bar" role="progressbar" aria-label={t('co.restore.progress.label')} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <span className="co-progress-fill" style={{ width: `${Math.max(pct, 3)}%` }} />
      </div>
      <p className="co-progress-step">{t(seconds >= LONG_AFTER_S ? 'co.restore.step.long' : redraw ? 'co.restore.step.redraw' : steps[step].key)}</p>
      {!redraw && <p className="co-progress-meta">{t('co.restore.progress.meta', { n: step + 1, total: steps.length, time })}</p>}
    </div>
  )
}
