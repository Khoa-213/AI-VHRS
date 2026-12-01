/**
 * A customer's photo as the order uses it: turned first, then cut to the crop box, as the backend does
 * (`_apply_orientation`). The box is in the turned picture, as fractions (0..1) or as pixels. Drawn with SVG, so the
 * signed link needs no CORS.
 */

/** The SVG transform that puts a `w` x `h` picture turned clockwise by `rotation` into the box [0, W] x [0, H]. */
export function turn(rotation: number, w: number, h: number): string {
  if (rotation === 90) return `translate(${h} 0) rotate(90)`
  if (rotation === 180) return `translate(${w} ${h}) rotate(180)`
  if (rotation === 270) return `translate(0 ${w}) rotate(-90)`
  return ''
}

/** The part of a `w` x `h` picture the order uses, in the turned picture: [x, y, width, height] (the SVG viewBox). */
export function orientedBox(rotation: number, cropBox: Record<string, unknown> | null, w: number, h: number): [number, number, number, number] {
  const quarter = rotation === 90 || rotation === 270
  const W = quarter ? h : w
  const H = quarter ? w : h
  let [x, y, cw, ch] = [0, 0, W, H]
  const box = cropBox ? ['x', 'y', 'w', 'h'].map((k) => Number(cropBox[k])) : null
  if (box && box.every(Number.isFinite)) {
    const frac = Math.max(...box) <= 1
    x = Math.max(0, frac ? box[0] * W : box[0])
    y = Math.max(0, frac ? box[1] * H : box[1])
    cw = Math.min(W - x, frac ? box[2] * W : box[2])
    ch = Math.min(H - y, frac ? box[3] * H : box[3])
  }
  if (cw < 8 || ch < 8) [x, y, cw, ch] = [0, 0, W, H]
  return [x, y, cw, ch]
}
