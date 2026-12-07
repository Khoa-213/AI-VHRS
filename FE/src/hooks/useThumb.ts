import { useLayoutEffect, useRef } from 'react'

/** Where each group's pill last stood: a screen drawn again (the queue on every address change) starts from there. */
const lastThumb = new Map<string, [number, number, number, number]>()

/** A pill that slides under the pressed button of a group (owner 2026-12-06). The group gets `--tx` / `--ty` / `--tw` /
    `--th` from the pressed button (`aria-pressed` or `aria-selected`); `data-ready` turns the slide on once the pill
    stands somewhere, so it never slides in from the edge. Pair with `.sq-pills` and a `.sq-thumb` child. */
export function useThumb<T extends HTMLElement>(name: string, deps: unknown[]) {
  const ref = useRef<T>(null)
  useLayoutEffect(() => {
    const box = ref.current
    if (!box) return
    const set = (x: number, y: number, w: number, h: number) => {
      box.style.setProperty('--tx', `${x}px`); box.style.setProperty('--ty', `${y}px`)
      box.style.setProperty('--tw', `${w}px`); box.style.setProperty('--th', `${h}px`)
    }
    const place = () => {
      const on = box.querySelector<HTMLElement>('[aria-pressed="true"],[aria-selected="true"]')
      if (!on) return
      const was = lastThumb.get(name)
      if (!('ready' in box.dataset) && was) {
        set(...was)
        void box.offsetWidth
        box.dataset.ready = ''
      }
      const at: [number, number, number, number] = [on.offsetLeft, on.offsetTop, on.offsetWidth, on.offsetHeight]
      set(...at)
      lastThumb.set(name, at)
    }
    place()
    const frame = requestAnimationFrame(() => { box.dataset.ready = '' })
    const watch = new ResizeObserver(place)
    watch.observe(box)
    box.querySelectorAll('button').forEach((b) => watch.observe(b))
    return () => { cancelAnimationFrame(frame); watch.disconnect() }
  }, deps)
  return ref
}
