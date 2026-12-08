import { useSyncExternalStore } from 'react'
import { api } from './api'

/**
 * The pieces on the landing page's gallery wall: only the workshop's showcase posts (`GET /catalog/showcase`, public,
 * `BE/docs/FE_API_GUIDE.md` 7o and 7o-2). A post made from a customer's order (a QC-passed photo of what the robot wrote)
 * is returned only while that customer allows it; the backend never returns the others and hides the posts at once when
 * the consent is taken back. The answer names no order, customer or order code, and the wall shows nothing else: no
 * sample drawn from the catalog, no picture kept from an earlier visit (a post that was hidden must not stay on screen).
 *
 * What hangs on the wall (owner 2026-12-08): for a post made from an order, what the customer sent (`sketch_url`: page 1 of
 * the customer's sketch drawn by the backend in the order's paper, pen and ink, the "what the customer sent" picture of the
 * order page, without the order code); the QC photo of the written piece (`image_url`) is the real piece the detail card
 * opens on request (`photo`). A post the workshop uploaded itself, or an order sent without a sketch, hangs its photo.
 *
 * The wall never waits for the pictures: the frames hang as soon as the list answered and each picture drops in when it
 * arrives, in the order of the wall. A picture is read as a file (a same-origin address the 3D walk can use as a
 * texture; the signed `image_url` is only good for an hour) and made smaller once.
 */
export interface GalleryPiece {
  id: string
  /** The workshop's own title of the post (shown as written). */
  title: string
  description: string | null
  /** A same-origin object address (also usable as a 3D texture); null while the picture is on its way. */
  image: string | null
  /** Width / height of the picture. */
  aspect: number
  /** The QC photo of the written piece (signed link, good for an hour) when the wall shows the sketch; null otherwise. */
  photo: string | null
  /** Backend order type code (`OT3_TEMPLATE`), shown with `ot.<code>`; null when the post has none. */
  orderType: string | null
  /** When the post went up (ISO). */
  posted: string | null
}

/** Pieces on the wall (the backend allows up to 50). */
const WANTED = 20
/** Pictures asked for at the same time. */
const TOGETHER = 4
const PICTURE_WIDTH = 840
/** Portrait sheet: what a frame is cut for before its picture is in. */
const SHEET_ASPECT = 0.707
/** What earlier versions kept in the browser (samples made from the catalog): removed, never shown again. */
const OLD_MANIFEST = 'aivhrs-gallery-v2'
const OLD_CACHE = 'aivhrs-gallery-v2'

const ORDER_TYPES = new Set(['OT1_COPY_RESTORE', 'OT2_LEARNED_STYLE', 'OT3_TEMPLATE'])

// ---------- the store the wall reads ----------

interface State { pieces: GalleryPiece[] | null; failed: boolean }
let state: State = { pieces: null, failed: false }
const listeners = new Set<() => void>()
const set = (next: Partial<State>) => { state = { ...state, ...next }; listeners.forEach((l) => l()) }
const patch = (id: string, change: Partial<GalleryPiece>) => {
  if (!state.pieces) return
  set({ pieces: state.pieces.map((p) => (p.id === id ? { ...p, ...change } : p)) })
}
const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb) } }

/**
 * The wall's pieces (null until the list answered) and whether there is nothing to show: the call failed, the workshop
 * has no visible post, or no picture could be read. The wall is left out then.
 */
export function useGallery(): State {
  return useSyncExternalStore(subscribe, () => state)
}

// ---------- pictures ----------

/** A picture wider than the wall and the card ever show it is made smaller (WebP). */
async function shrink(blob: Blob): Promise<{ blob: Blob; aspect: number }> {
  const bitmap = await createImageBitmap(blob)
  const aspect = bitmap.width / bitmap.height
  try {
    if (bitmap.width <= PICTURE_WIDTH) return { blob, aspect }
    const canvas = document.createElement('canvas')
    canvas.width = PICTURE_WIDTH
    canvas.height = Math.round(PICTURE_WIDTH / aspect)
    const ctx = canvas.getContext('2d')
    if (!ctx) return { blob, aspect }
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    const small = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/webp', 0.88))
    return { blob: small && small.size < blob.size ? small : blob, aspect }
  } finally {
    bitmap.close()
  }
}

/** Runs `job` over `items`, `TOGETHER` at a time, in order. */
async function inTurn<T>(items: T[], job: (item: T) => Promise<void>): Promise<void> {
  let next = 0
  const worker = async () => {
    while (next < items.length) {
      const item = items[next++]
      await job(item).catch(() => undefined)
    }
  }
  await Promise.all(Array.from({ length: Math.min(TOGETHER, items.length) }, worker))
}

/** Sample pictures an earlier version kept in this browser. */
function forgetOld(): void {
  try { localStorage.removeItem(OLD_MANIFEST) } catch { /* private mode */ }
  try { if ('caches' in window) void caches.delete(OLD_CACHE).catch(() => undefined) } catch { /* no Cache Storage */ }
}

// ---------- the wall ----------

interface RawShowcase {
  id: number
  image_url: string | null
  sketch_url?: string | null
  title: string
  description: string | null
  order_type: string | null
  created_at: string | null
}

async function load(): Promise<void> {
  const rows = (await api<RawShowcase[]>(`/catalog/showcase?limit=${WANTED}`, { auth: false }))
    .filter((r) => !!r.image_url && !!r.title?.trim())
  if (!rows.length) {
    // Nothing posted yet: the next time the landing page is opened (even without a reload) it asks again.
    started = false
    set({ pieces: null, failed: true })
    return
  }
  // The frames hang now; each picture drops in when it arrives.
  set({
    failed: false,
    pieces: rows.map((r) => ({
      id: `showcase-${r.id}`, title: r.title.trim(), description: r.description?.trim() || null,
      image: null, aspect: SHEET_ASPECT, photo: r.sketch_url ? r.image_url : null,
      orderType: r.order_type && ORDER_TYPES.has(r.order_type) ? r.order_type : null,
      posted: r.created_at,
    })),
  })
  const lost = new Set<string>()
  await inTurn(rows, async (r) => {
    const id = `showcase-${r.id}`
    const read = async (url: string) => {
      const res = await fetch(url)
      if (!res.ok) throw new Error(String(res.status))
      return shrink(await res.blob())
    }
    try {
      const small = await read(r.sketch_url || r.image_url!)
      patch(id, { image: URL.createObjectURL(small.blob), aspect: small.aspect })
    } catch {
      // The sketch could not be read: the photo hangs instead, with no separate close-up.
      try {
        if (!r.sketch_url) throw new Error('no sketch')
        const small = await read(r.image_url!)
        patch(id, { image: URL.createObjectURL(small.blob), aspect: small.aspect, photo: null })
      } catch {
        lost.add(id)
      }
    }
  })
  // A post whose picture could not be read would be an empty frame for good: it leaves the wall.
  const hung = (state.pieces ?? []).filter((p) => !lost.has(p.id) && !!p.image)
  if (hung.length) set({ pieces: hung })
  else set({ pieces: null, failed: true })
}

let started = false

/** Asked once per visit, as early as the landing page is up. Safe to call again: it only starts over after a failure. */
export function startGallery(): void {
  if (started) return
  started = true
  forgetOld()
  load().catch(() => {
    // The server was asleep or offline: nothing is shown, and the next visit tries again.
    started = false
    set({ pieces: null, failed: true })
  })
}
