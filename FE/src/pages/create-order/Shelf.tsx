import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import './shelf.css'

export interface ShelfGroup<T> {
  key: string
  label: string
  items: T[]
}

const GAP = 14

/** How the hidden items look in the "+N" stack: a CSS background (a colour, or a picture) and the stack's size (px). */
export interface ShelfPeek<T> {
  w: number
  h: number
  background?: (item: T) => string | undefined
}

/**
 * Choices in groups, one row per group, without scrolling sideways: a row shows as many as fit and ends with "+N",
 * which (like "See all") opens the whole group in a dialog. The chosen item always shows in its row: when it is past
 * the visible ones it takes the first place. Picking in the dialog closes it. `tile` is the width of one item (px); the
 * "+N" is one more item: a small fanned stack of the hidden ones (`peek`), spread wider on hover.
 */
export default function Shelf<T>({ groups, tile, peek, keyOf, isOn, render, onPicked }: {
  groups: ShelfGroup<T>[]
  tile: number
  peek: ShelfPeek<T>
  keyOf: (item: T) => number | string
  isOn: (item: T) => boolean
  /** One item: a button that picks it. */
  render: (item: T) => ReactNode
  /** Called after a pick in the dialog (the item's own button already picked it). */
  onPicked?: () => void
}) {
  const t = useT()
  const [open, setOpen] = useState<string | null>(null)
  const shown = groups.filter((g) => g.items.length > 0)
  const dialogGroup = shown.find((g) => g.key === open) ?? null

  return (
    <div className="co-shelf" style={{ '--tile': `${tile}px` } as CSSProperties}>
      {shown.map((g) => (
        <section key={g.key} className="co-shelf-sec" aria-label={g.label}>
          {shown.length > 1 && (
            <div className="co-shelf-head">
              <span className="co-shelf-title">{g.label} <span className="co-shelf-n">{g.items.length}</span></span>
              <button type="button" className="vh-link co-shelf-more" onClick={() => setOpen(g.key)}>{t('co.shelf.seeAll', { n: g.items.length })}</button>
            </div>
          )}
          <Row group={g} tile={tile} peek={peek} keyOf={keyOf} isOn={isOn} render={render} onMore={() => setOpen(g.key)} />
        </section>
      ))}
      {dialogGroup && (
        <ShelfDialog
          group={dialogGroup}
          keyOf={keyOf}
          render={render}
          onClose={() => setOpen(null)}
          onPicked={() => {
            setOpen(null)
            onPicked?.()
          }}
        />
      )}
    </div>
  )
}

function Row<T>({ group, tile, peek, keyOf, isOn, render, onMore }: {
  group: ShelfGroup<T>
  tile: number
  peek: ShelfPeek<T>
  keyOf: (item: T) => number | string
  isOn: (item: T) => boolean
  render: (item: T) => ReactNode
  onMore: () => void
}) {
  const t = useT()
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    setWidth(el.clientWidth)
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const fit = (w: number) => Math.max(1, Math.floor((w + GAP) / (tile + GAP)))
  const all = group.items
  // A full row gives its last place to the "+N" stack.
  const room = width ? (fit(width) >= all.length ? all.length : Math.max(1, fit(width) - 1)) : all.length
  const at = all.findIndex(isOn)
  const order = at >= room ? [all[at], ...all.filter((_, i) => i !== at)] : all
  const visible = order.slice(0, room)
  const hidden = all.length - visible.length

  return (
    <div className="co-shelf-row" ref={box}>
      {visible.map((item) => <div key={keyOf(item)} className="co-shelf-cell">{render(item)}</div>)}
      {hidden > 0 && (
        <div className="co-shelf-cell">
          <button type="button" className="co-shelf-plus" aria-label={t('co.shelf.seeAll', { n: all.length })} onClick={onMore}>
            <span className="co-shelf-stack" style={{ width: peek.w, height: peek.h }} aria-hidden="true">
              {order.slice(room, room + 3).reverse().map((item, i, list) => (
                <span key={keyOf(item)} className="co-shelf-card" style={{ '--i': list.length - 1 - i, background: peek.background?.(item) } as CSSProperties} />
              ))}
              <b className="co-shelf-count">+{hidden}</b>
            </span>
            <span className="co-shelf-plus-label">{t('co.shelf.more')}</span>
          </button>
        </div>
      )}
    </div>
  )
}

/** The whole group, as a grid, in a modal dialog. A click on an item picks it (its own button) and closes the dialog. */
function ShelfDialog<T>({ group, keyOf, render, onClose, onPicked }: {
  group: ShelfGroup<T>
  keyOf: (item: T) => number | string
  render: (item: T) => ReactNode
  onClose: () => void
  onPicked: () => void
}) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = dialog.current
    if (d && !d.open) d.showModal()
  }, [])

  return (
    <dialog ref={dialog} className="co-shelf-dialog" aria-labelledby="co-shelf-dialog-title" onClose={onClose} onCancel={onClose}>
      <header className="co-shelf-dialog-head">
        <b id="co-shelf-dialog-title">{group.label} <span className="co-shelf-n">{group.items.length}</span></b>
        <button type="button" className="co-shelf-x" aria-label={t('co.quick.close')} onClick={() => dialog.current?.close()}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      {/* A pick bubbles up from the item's own button: the dialog closes after it. */}
      <div
        className="co-shelf-grid"
        onClick={(e) => {
          const b = (e.target as HTMLElement).closest('button')
          if (b && !b.disabled) onPicked()
        }}
      >
        {group.items.map((item) => <div key={keyOf(item)} className="co-shelf-cell">{render(item)}</div>)}
      </div>
    </dialog>
  )
}
