import { useT } from '../../i18n'

const STEPS = ['create', 'write', 'tips', 'photo', 'check', 'submit', 'use'] as const

/**
 * How a handwriting style is made, step by step, for the customer: on the list of styles (open while there is none yet)
 * and on the writer page (closed). Words only; the boxes of the writer are the example.
 */
export default function StyleGuide({ open = false }: { open?: boolean }) {
  const t = useT()
  return (
    <details className="hs-guide" open={open}>
      <summary>{t('hs.g.title')}</summary>
      <ol>
        {STEPS.map((k) => (
          <li key={k}>
            <b>{t(`hs.g.${k}.t`)}</b>
            <span>{t(`hs.g.${k}.d`)}</span>
          </li>
        ))}
      </ol>
    </details>
  )
}
