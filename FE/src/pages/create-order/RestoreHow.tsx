import { useT } from '../../i18n'
import type { RestoredHow } from '../../services/orderAi'

/** The AI was asked for this photo and what came of it, as a short second label (`restored[].ai` -> `co.how.tag.*`).
 *  Nothing for NONE (the AI was not asked) and for READING / PICTURE (the first label already says "+ AI"). */
const TAG: Record<string, string> = {
  UNAVAILABLE: 'unavailable', FAILED: 'silent', ERROR: 'silent', PICTURE_FAILED: 'unused', PICTURE_UNFIT: 'unused',
  CHECKED: 'checked',
}

/** Between the photos and the restoration (owner 2026-12-20): a label saying how the restoration below was made, by the
 *  system alone or by the system with the AI. Labels only, no sentence about what the system does; "AI", never a
 *  provider or a model. A caption on a hairline, not a pill: a mark (ring = system, filled = with the AI, turning while
 *  it works), the label, and the line running on to the edge. While it works the label already says who is at it (`ai`:
 *  a photo the AI answered for at the upload), so the customer never reads "AI" for a photo the AI did not see. One row per photo when the photos differ. A list, not a
 *  div: the photo rows above are divs and stay the last of their kind. */
export function RestoreHow({ how, working, ai }: { how: RestoredHow[]; working: boolean; ai: boolean }) {
  const t = useT()
  if (working) {
    return (
      <ul className="co-made-list" role="status">
        <li className="co-made co-made--busy"><span className="co-made-mark" aria-hidden="true" /><span className="co-made-by">{t(ai ? 'co.how.working.SYSTEM_AI' : 'co.how.working.SYSTEM')}</span></li>
      </ul>
    )
  }
  if (how.length === 0) return null
  const same = how.every((h) => h.by === how[0].by && h.ai === how[0].ai)
  return (
    <ul className="co-made-list" role="status">
      {(same ? [how[0]] : how).map((h, i) => (
        <li className={`co-made${h.by === 'SYSTEM_AI' ? ' co-made--ai' : ''}`} key={i}>
          <span className="co-made-mark" aria-hidden="true" />
          {!same && <span className="co-made-photo">{t('co.how.photo', { n: i + 1 })}</span>}
          <span className="co-made-by">{t(`co.how.by.${h.by}`)}</span>
          {h.by === 'SYSTEM' && TAG[h.ai] && <span className="co-made-tag">{t(`co.how.tag.${TAG[h.ai]}`)}</span>}
        </li>
      ))}
    </ul>
  )
}
