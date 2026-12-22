import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTn } from '../../i18n'
import './tile-name.css'

/**
 * A tile's name, cut to two lines on the shelf. When the mouse rests on the tile (or the keyboard focuses it) a small
 * bubble above the tile shows the whole name, with `detail` under it when given (owner 2026-12-21: long paper names
 * ended in "..." with no way to read them). The bubble is put in <body> (or in the
 * open dialog, which sits above <body>) so the shelf's scrolling row never cuts it.
 * Nothing shows on touch: a tap picks the tile.
 */
export default function TileName({ name: stored, detail, className = 'co-ptile-name' }: { name: string; detail?: string; className?: string }) {
  const name = useTn()(stored)                                   // catalog names in the language in use
  const ref = useRef<HTMLSpanElement>(null)
  const tip = useRef<HTMLSpanElement>(null)
  const [at, setAt] = useState<{ rect: DOMRect; host: Element } | null>(null)
  const [pos, setPos] = useState<{ left: number; top: number; below: boolean } | null>(null)

  useEffect(() => {
    const tile = ref.current?.parentElement
    if (!tile) return
    let timer = 0
    const show = () => {
      const el = ref.current
      if (!el) return
      const cut = el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1
      if (!cut && !detail) return
      timer = window.setTimeout(() => setAt({ rect: tile.getBoundingClientRect(), host: tile.closest('dialog') ?? document.body }), 120)
    }
    const hide = () => { window.clearTimeout(timer); setAt(null); setPos(null) }
    const enter = (e: PointerEvent) => { if (e.pointerType !== 'touch') show() }
    const focus = () => { if (tile.matches(':focus-visible')) show() }
    tile.addEventListener('pointerenter', enter)
    tile.addEventListener('pointerleave', hide)
    tile.addEventListener('focus', focus)
    tile.addEventListener('blur', hide)
    tile.addEventListener('click', hide)
    window.addEventListener('scroll', hide, true)
    return () => {
      hide()
      tile.removeEventListener('pointerenter', enter)
      tile.removeEventListener('pointerleave', hide)
      tile.removeEventListener('focus', focus)
      tile.removeEventListener('blur', hide)
      tile.removeEventListener('click', hide)
      window.removeEventListener('scroll', hide, true)
    }
  }, [detail])

  // Place the bubble once its size is known: centred above the tile, kept inside the window, below the tile when
  // there is no room above.
  useLayoutEffect(() => {
    if (!at || !tip.current) return
    const { rect } = at
    const w = tip.current.offsetWidth
    const h = tip.current.offsetHeight
    const left = Math.min(Math.max(8, rect.left + rect.width / 2 - w / 2), window.innerWidth - w - 8)
    const below = rect.top - h - 10 < 8
    setPos({ left, top: below ? rect.bottom + 8 : rect.top - h - 8, below })
  }, [at])

  return (
    <>
      <span ref={ref} className={className}>{name}</span>
      {at && createPortal(
        <span ref={tip} className={`co-tilename${pos ? ' on' : ''}${pos?.below ? ' below' : ''}`} role="tooltip"
          style={pos ? { left: pos.left, top: pos.top } : { left: 0, top: 0 }}>
          <b>{name}</b>
          {detail && <span>{detail}</span>}
        </span>,
        at.host,
      )}
    </>
  )
}
