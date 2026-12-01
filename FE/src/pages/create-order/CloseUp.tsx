import { useEffect, useState } from 'react'
import { useT } from '../../i18n'
import './close-up.css'

/**
 * A close-up of the written part of a page picture the backend drew (the sketch or the styled preview). In the preview box
 * a whole sheet is about 230 px wide, so a 0.3 mm and a 0.7 mm line differ by less than a pixel and the ink colour of such
 * thin lines is lost: the customer picked a pen or an ink and saw no change. This crops the same picture to its writing,
 * so the line and the ink show. Nothing is drawn here: it is the backend's picture, only cut and enlarged.
 *
 * The writing is found as the pixels much darker than the paper (the paper's tone is the picture's median); the faint
 * diagonal watermark is far lighter, and the watermark band along the bottom edge is left out.
 */
const SAMPLE_W = 320          // width the picture is analysed at
const DARKER = 0.6            // a writing pixel is darker than 60 % of the paper's luminance
const BOTTOM_BAND = 0.07      // the watermark band along the bottom edge
const MAX_OUT_W = 960         // width of the close-up picture

const luminance = (r: number, g: number, b: number) => 0.2126 * r + 0.7152 * g + 0.0722 * b

/** The box [x0, y0, x1, y1] of the first line of writing in a picture of a page (RGBA pixels, `w` × `h`), or null. */
function firstLine(px: Uint8ClampedArray, w: number, h: number): [number, number, number, number] | null {
  const lums: number[] = []
  for (let i = 0; i < px.length; i += 16) lums.push(luminance(px[i], px[i + 1], px[i + 2]))
  lums.sort((a, b) => a - b)
  const limit = lums[Math.floor(lums.length / 2)] * DARKER          // the paper is the median tone
  const rows = Math.floor(h * (1 - BOTTOM_BAND))
  const isInk = (x: number, y: number) => {
    const i = (y * w + x) * 4
    return luminance(px[i], px[i + 1], px[i + 2]) < limit
  }
  const rowHasInk = (y: number) => {
    for (let x = 0; x < w; x++) {
      if (isInk(x, y)) return true
    }
    return false
  }
  let first = -1
  for (let y = 0; y < rows && first < 0; y++) {
    if (rowHasInk(y)) first = y
  }
  if (first < 0) return null
  // The line ends at a blank band this tall (accents and descenders stay with it).
  const gap = Math.max(2, Math.round(h * 0.012))
  let last = first
  for (let y = first + 1, blank = 0; y < rows && blank <= gap; y++) {
    if (rowHasInk(y)) {
      last = y
      blank = 0
    } else {
      blank++
    }
  }
  let x0 = w, x1 = -1
  for (let y = first; y <= last; y++) {
    for (let x = 0; x < w; x++) {
      if (!isInk(x, y)) continue
      x0 = Math.min(x0, x)
      x1 = Math.max(x1, x)
    }
  }
  return [x0, first, x1, last]
}

export default function CloseUp({ src }: { src: string | null }) {
  const t = useT()
  const [shot, setShot] = useState<{ src: string; url: string } | null>(null)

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
        const box = firstLine(px, sw, sh)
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
  }, [src])

  // Only the close-up of the picture on screen: an older one never shows under a newer picture.
  if (!src || !shot || shot.src !== src) return null
  return (
    <figure className="co-closeup">
      <figcaption>{t('co.closeUp')}</figcaption>
      <img src={shot.url} alt={t('co.closeUpAlt')} />
    </figure>
  )
}
