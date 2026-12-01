import { useEffect, useRef, useState } from 'react'
import { MagnifyingGlassPlus, X } from '@phosphor-icons/react'
import { useT } from '../../i18n'
import './close-up.css'

/**
 * A close-up of the written part of a page picture the backend drew (the sketch or the styled preview). In the preview box
 * a whole sheet is about 230 px wide, so a 0.3 mm and a 0.7 mm line differ by less than a pixel and the ink colour of such
 * thin lines is lost: the customer picked a pen or an ink and saw no change. This crops the same picture to its writing,
 * so the line and the ink show. Nothing is drawn here: it is the backend's picture, only cut and enlarged.
 *
 * Finding the writing: since the sketch is drawn on the paper's own sheet picture (BE 7z-15), a letter paper carries
 * printed flowers, lines and words that are darker than the paper too. So a writing pixel is one of the **ink's colour**
 * (as picked, or multiplied by the paper's tone, which is how the backend lays a transparent ink on the paper), and the
 * line shown is the first one that holds a fair share of the ink, not merely the first dark one. Without the ink's colour
 * it falls back to "much darker than the paper". The faint diagonal watermark is far lighter, and the watermark band
 * along the bottom edge is left out.
 */
const SAMPLE_W = 640          // width the picture is analysed at: a thin line must keep its colour at this size
const DARKER = 0.6            // without the ink's colour: a writing pixel is darker than 60 % of the paper's luminance
const INK_NEAR = 62           // with it: at most this far (RGB distance) from the ink as it lies on the paper
const INK_BELOW_PAPER = 0.85  // and darker than 85 % of the paper, so an ink close to the paper's tone finds nothing wrong
const LINE_SHARE = 0.35       // a line of writing holds at least this share of the fullest line's ink
const BOTTOM_BAND = 0.07      // the watermark band along the bottom edge
const MAX_OUT_W = 960         // width of the close-up picture

type Rgb = [number, number, number]
type Box = [number, number, number, number]

const luminance = (r: number, g: number, b: number) => 0.2126 * r + 0.7152 * g + 0.0722 * b
const hexRgb = (hex: string | null | undefined): Rgb | null => {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex?.trim() ?? '')
  if (!m) return null
  const n = parseInt(m[1], 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

/** The paper: the median of each channel, the writing being a small part of the page. */
function paperTone(px: Uint8ClampedArray): Rgb {
  const ch: number[][] = [[], [], []]
  for (let i = 0; i < px.length; i += 16) {
    ch[0].push(px[i])
    ch[1].push(px[i + 1])
    ch[2].push(px[i + 2])
  }
  return ch.map((c) => c.sort((a, b) => a - b)[Math.floor(c.length / 2)]) as Rgb
}

/** The box [x0, y0, x1, y1] of the first full line of writing in a picture of a page (RGBA pixels, `w` × `h`), or null. */
function writingLine(px: Uint8ClampedArray, w: number, h: number, ink: Rgb | null): Box | null {
  const paper = paperTone(px)
  const paperL = luminance(...paper)
  const targets: [Rgb, Rgb] | null = ink ? [ink, ink.map((v, k) => (v * paper[k]) / 255) as Rgb] : null
  const isInk = (x: number, y: number) => {
    const i = (y * w + x) * 4
    const r = px[i], g = px[i + 1], b = px[i + 2]
    const l = luminance(r, g, b)
    if (!targets) return l < paperL * DARKER
    if (l >= paperL * INK_BELOW_PAPER) return false
    const [a, m] = targets
    const near = Math.min(Math.hypot(r - a[0], g - a[1], b - a[2]), Math.hypot(r - m[0], g - m[1], b - m[2]))
    return near < INK_NEAR
  }

  const rows = Math.floor(h * (1 - BOTTOM_BAND))
  const count = new Array<number>(rows).fill(0)
  for (let y = 0; y < rows; y++) {
    for (let x = 0; x < w; x++) if (isInk(x, y)) count[y]++
  }

  // Lines: runs of rows with ink, joined across a blank band this tall (accents and descenders stay with their line).
  const gap = Math.max(2, Math.round(h * 0.012))
  const lines: { y0: number; y1: number; sum: number }[] = []
  for (let y = 0; y < rows; y++) {
    if (!count[y]) continue
    const prev = lines[lines.length - 1]
    if (prev && y - prev.y1 <= gap + 1) {
      prev.y1 = y
      prev.sum += count[y]
    } else {
      lines.push({ y0: y, y1: y, sum: count[y] })
    }
  }
  const most = Math.max(0, ...lines.map((l) => l.sum))
  const line = lines.find((l) => l.sum >= most * LINE_SHARE && l.sum >= 4)
  if (!line) return null

  // Its width without the odd stray pixel at either end (a printed flower beside the words, a speck).
  const cols = new Array<number>(w).fill(0)
  for (let y = line.y0; y <= line.y1; y++) {
    for (let x = 0; x < w; x++) if (isInk(x, y)) cols[x]++
  }
  const trim = line.sum * 0.02
  const edge = (from: number, step: 1 | -1) => {
    let x = from
    let seen = cols[x]
    while (seen <= trim) {
      const next = x + step
      if (next < 0 || next >= w) break
      x = next
      seen += cols[x]
    }
    return x
  }
  const x0 = edge(0, 1)
  const x1 = Math.max(x0, edge(w - 1, -1))
  return [x0, line.y0, x1, line.y1]
}

export default function CloseUp({ src, ink = null }: {
  src: string | null
  /** The ink's colour (#RRGGBB): the writing is found by it, not mistaken for what is printed on the paper. */
  ink?: string | null
}) {
  const t = useT()
  const [shot, setShot] = useState<{ src: string; url: string } | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    if (!src) return
    let live = true
    const img = new Image()
    // A blob URL is our own; a link to the API needs CORS, or the canvas is refused and there is simply no close-up.
    if (!src.startsWith('blob:') && !src.startsWith('data:')) img.crossOrigin = 'anonymous'
    img.onload = () => {
      if (!live) return
      try {
        const W = img.naturalWidth, H = img.naturalHeight
        if (!W || !H) return setShot(null)
        const sw = Math.min(SAMPLE_W, W), sh = Math.round((H * sw) / W)
        const c = document.createElement('canvas')
        c.width = sw
        c.height = sh
        const g = c.getContext('2d', { willReadFrequently: true })
        if (!g) return setShot(null)
        g.drawImage(img, 0, 0, sw, sh)
        const px = g.getImageData(0, 0, sw, sh).data
        const box = writingLine(px, sw, sh, hexRgb(ink)) ?? (ink ? writingLine(px, sw, sh, null) : null)
        if (!box) return setShot(null)
        const [x0, y0, x1, y1] = box
        // Room around the writing, in the full-size picture.
        const k = W / sw
        const pad = Math.max(4, (y1 - y0) * 0.35)
        const cx = Math.max(0, (x0 - pad) * k), cy = Math.max(0, (y0 - pad) * k)
        const cw = Math.min(W - cx, (x1 - x0 + 2 * pad) * k), ch = Math.min(H - cy, (y1 - y0 + 2 * pad) * k)
        const out = document.createElement('canvas')
        const ow = Math.min(MAX_OUT_W, Math.round(cw * 2))
        out.width = ow
        out.height = Math.round((ch * ow) / cw)
        const o = out.getContext('2d')
        if (!o) return setShot(null)
        o.imageSmoothingQuality = 'high'
        o.drawImage(img, cx, cy, cw, ch, 0, 0, out.width, out.height)
        setShot({ src, url: out.toDataURL('image/png') })
      } catch {
        setShot(null)            // a picture from another origin without CORS: no close-up
      }
    }
    img.onerror = () => live && setShot(null)
    img.src = src
    return () => {
      live = false
    }
  }, [src, ink])

  // Only the close-up of the picture on screen: an older one never shows under a newer picture.
  if (!src || !shot || shot.src !== src) return null
  // One line of text under the picture (owner 2026-12-01: the picture itself took too much room). Hovering it peeks at
  // the close-up; a click opens it large.
  return (
    <div className="co-closeup">
      <button type="button" className="co-closeup-link" aria-haspopup="dialog" onClick={() => dialog.current?.showModal()}>
        <MagnifyingGlassPlus size={15} weight="bold" aria-hidden="true" />
        <span>{t('co.closeUpOpen')}</span>
        <span className="co-closeup-peek" aria-hidden="true"><img src={shot.url} alt="" /></span>
      </button>
      <dialog
        ref={dialog}
        className="co-closeup-dialog"
        aria-label={t('co.closeUp')}
        // A click on the dimmed backdrop lands on the dialog itself: it closes.
        onClick={(e) => { if (e.target === e.currentTarget) e.currentTarget.close() }}
      >
        <figure>
          <figcaption>
            <span>{t('co.closeUp')}</span>
            <button type="button" className="co-closeup-x" aria-label={t('co.closeUpClose')} onClick={() => dialog.current?.close()}>
              <X size={18} aria-hidden="true" />
            </button>
          </figcaption>
          <img src={shot.url} alt={t('co.closeUpAlt')} />
        </figure>
      </dialog>
    </div>
  )
}
