import { useEffect, useState } from 'react'
import { ApiError } from '../../services/api'
import { orderErrorKey } from '../../services/orders'

/** The two pictures of a paper while it is edited: the product photo and the flat picture of one sheet. */

export const PICTURE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const MAX_BYTES = 5 * 1024 * 1024
/** The backend's `FACE_WRONG_SHAPE`: the sheet picture's proportion may be this far from the paper's. */
const FACE_TOLERANCE = 0.06

export interface Picture {
  /** Chosen but not sent yet. */
  file: File | null
  /** Object URL of `file`, '' without one. */
  preview: string
  width: number
  height: number
  /** The saved picture is to be taken off. */
  remove: boolean
  /** Why the last chosen file was not accepted (a translation key). */
  error: string
}

const EMPTY: Picture = { file: null, preview: '', width: 0, height: 0, remove: false, error: '' }

export function usePicture(saved: string | null) {
  const [p, setP] = useState<Picture>(EMPTY)
  useEffect(() => () => { if (p.preview) URL.revokeObjectURL(p.preview) }, [p.preview])

  const pick = (file: File) => {
    const refuse = (error: string) => setP((old) => ({ ...old, error }))
    if (!PICTURE_TYPES.includes(file.type)) return refuse('mg.pic.type')
    if (file.size > MAX_BYTES) return refuse('mg.pic.big')
    const preview = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => setP({ ...EMPTY, file, preview, width: img.naturalWidth, height: img.naturalHeight })
    img.onerror = () => { URL.revokeObjectURL(preview); refuse('mg.pic.broken') }
    img.src = preview
  }
  /** Takes back a chosen file, else marks the saved picture to be removed. */
  const clear = () => setP((old) => (old.file ? EMPTY : { ...EMPTY, remove: !!saved }))

  return { ...p, shown: p.preview || (p.remove ? '' : saved ?? ''), changed: !!p.file || p.remove, pick, clear }
}
export type PictureDraft = ReturnType<typeof usePicture>

/** True when the chosen sheet picture does not have the proportion of a `w` × `h` mm sheet. */
export const faceOffShape = (p: PictureDraft, w: number, h: number) =>
  !!p.file && Math.abs(p.width / p.height - w / h) / (w / h) > FACE_TOLERANCE

export const pictureErrorKey = (e: unknown) =>
  e instanceof ApiError && e.code === 'FACE_WRONG_SHAPE' ? 'mg.pic.shapeServer' : orderErrorKey(e)
