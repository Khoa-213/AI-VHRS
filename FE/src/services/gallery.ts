import { useSyncExternalStore } from 'react'
import { api } from './api'
import {
  fetchStyledPreview, getInks, getPapers, getPens, getTemplates,
  type Ink, type Paper, type Pen, type SheetSize, type Template,
} from './orders'

/**
 * The pieces on the landing page's gallery wall. They come from the backend only:
 * 1. the workshop's showcase posts (`GET /catalog/showcase`, public), newest first;
 * 2. when there are fewer than `WANTED`, samples made from the newest catalog (paper, a pen that fits it, one of that
 *    pen's inks, a writing style) and drawn by the backend from the strokes the robot follows
 *    (`POST /catalog/templates/{id}/preview` with the materials), so no letter is drawn with a web font.
 *
 * Speed (measured 2026-12-04: the backend needs 1.5 to 2.3 s per picture and sends 720 KB, ten together 14 s):
 * - the wall never waits for the pictures: the frames hang as soon as the catalog answered (two small calls) and each
 *   picture drops into its frame when it arrives, the first frames of the wall first;
 * - every picture is made smaller once (WebP, `PICTURE_WIDTH` wide, about a tenth of the size) and kept in the browser's
 *   Cache Storage under the materials it was drawn from, with the list of pieces in localStorage: the next visit shows the
 *   whole wall at once and only a piece whose materials changed is drawn again.
 */
export interface GalleryPiece {
  id: string
  source: 'showcase' | 'sample'
  /** English catalog name of a sample (translate with `tn`), or the workshop's own title of a showcase post. */
  title: string
  description: string | null
  /** A same-origin object address (also usable as a 3D texture); null while the picture is on its way. */
  image: string | null
  /** Width / height of the picture. */
  aspect: number
  /** Colour of the sheet, shown in the frame until the picture is in; null: unknown. */
  tone: string | null
  paper: string | null
  pen: string | null
  ink: string | null
  inkHex: string | null
  style: string | null
  size: string | null
}

const WANTED = 10
/**
 * Pictures asked for at the same time. Measured: the backend draws them one after the other (1.6 s for one, 3.6 s for
 * three, 12.4 s for ten), so asking for all at once only makes the first one as late as the last. Two at a time brings a
 * picture about every 1.3 s from the second second on, in the order of the wall.
 */
const TOGETHER = 2
const PICTURE_WIDTH = 840
/** ISO sheets, portrait: what a frame is cut for before its picture is in. */
const SHEET_ASPECT = 0.707
const MANIFEST = 'aivhrs-gallery-v2'
const CACHE = 'aivhrs-gallery-v2'

/** What the samples say: sample customer content, kept in Vietnamese (AGENTS.md, exceptions). */
const SAMPLES: { name: string; text: string; mm: number }[] = [
  { name: 'Tết greeting card', text: 'Chúc Mừng\nNăm Mới', mm: 16 },
  { name: 'Wedding invitation', text: 'Thu & Khang\nTrân trọng kính mời', mm: 13 },
  { name: 'Thank-you card', text: 'Cảm ơn bạn\nvì đã luôn ở bên', mm: 13 },
  { name: 'Calligraphy print', text: 'An Khang\nThịnh Vượng', mm: 18 },
  { name: 'Love letter', text: 'Gửi em, người thương\nAnh viết những dòng này\nvào một chiều mưa', mm: 10 },
  { name: 'Birthday card', text: 'Chúc mừng\nsinh nhật', mm: 16 },
  { name: 'Note for mother', text: 'Thương gửi mẹ\nCon cảm ơn mẹ thật nhiều', mm: 12 },
  { name: 'Opening day card', text: 'Khai Trương\nHồng Phát', mm: 17 },
  { name: 'Poem sheet', text: 'Quê hương là chùm khế ngọt\nCho con trèo hái mỗi ngày', mm: 10 },
  { name: 'Addressed envelope', text: 'Kính gửi cô Lan\n12 Lý Thường Kiệt, Hà Nội', mm: 11 },
]

/** Rows the backend's own tests left in the catalog are not something to show a visitor. */
const real = <T extends { code: string }>(rows: T[]) => rows.filter((r) => !/^pytest_/i.test(r.code))
const newest = <T extends { id: number }>(rows: T[]) => [...rows].sort((a, b) => b.id - a.id)
const sheet = (size: string): SheetSize => (size === 'A4' || size === 'A6' ? size : 'A5')
/** Letter heights in `SAMPLES` are for an A5 sheet. */
const letterScale = (size: string) => (size === 'A4' ? 1.5 : size === 'A6' ? 0.75 : 1)

/** Relative luminance of #RRGGBB (WCAG), 0 to 1; null when it is not a colour. */
function luminance(hex: string | null): number | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex ?? '')
  if (!m) return null
  const n = parseInt(m[1], 16)
  const lin = (c: number) => { const v = c / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4) }
  return 0.2126 * lin(n >> 16) + 0.7152 * lin((n >> 8) & 255) + 0.0722 * lin(n & 255)
}

/** WCAG contrast of two luminances, 1 (the same) to 21. */
const contrast = (a: number, b: number) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)

/**
 * The inks take turns, among those that can be read on this sheet (a pink line on a kraft sheet shows nothing).
 * A sheet with no colour entered is a photographed paper of unknown tone: it is treated as a mid-brown, so only dark inks
 * pass. An ink with no colour entered counts as black.
 */
function pickInk(inks: Ink[], paper: Paper, turn: number): Ink | null {
  if (!inks.length) return null
  const sheetLum = luminance(paper.toneHex) ?? 0.35
  const score = (ink: Ink) => contrast(sheetLum, luminance(ink.hex) ?? 0)
  const readable = inks.filter((ink) => score(ink) >= 3.5)
  if (readable.length) return readable[turn % readable.length]
  return [...inks].sort((x, y) => score(y) - score(x))[0]
}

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

/** The wall's pieces (null until the catalog answered or a saved wall was found) and whether nothing could be loaded. */
export function useGallery(): State {
  return useSyncExternalStore(subscribe, () => state)
}

// ---------- pictures: smaller, and kept between visits ----------

/** What a picture was drawn from; the picture kept under it is good as long as this does not change. */
const keyOf = (style: Template, sample: { text: string; mm: number }, paper: Paper, pen: Pen | null, ink: Ink | null) =>
  `/__gallery/${style.id}-${paper.id}-${pen?.id ?? 0}-${ink?.id ?? 0}-${sample.mm}-${encodeURIComponent(sample.text)}`

async function keep(): Promise<Cache | null> {
  try {
    return 'caches' in window ? await caches.open(CACHE) : null
  } catch {
    return null
  }
}

/** The backend's page is 1050 px wide and 720 KB; the wall and the card never show it wider than `PICTURE_WIDTH`. */
async function shrink(blob: Blob): Promise<{ blob: Blob; aspect: number }> {
  const bitmap = await createImageBitmap(blob)
  const aspect = bitmap.width / bitmap.height
  try {
    const width = Math.min(PICTURE_WIDTH, bitmap.width)
    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = Math.round(width / aspect)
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

/** Width / height of a picture, read by the browser's own decoder (off the main thread). */
function aspectOf(src: string): Promise<number> {
  return new Promise((resolve) => {
    const img = new Image()
    img.onload = () => resolve(img.naturalWidth > 0 ? img.naturalWidth / img.naturalHeight : SHEET_ASPECT)
    img.onerror = () => resolve(SHEET_ASPECT)
    img.src = src
  })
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

// ---------- the saved wall ----------

interface Saved extends Omit<GalleryPiece, 'image'> { key: string }

function readManifest(): Saved[] {
  try {
    const list: unknown = JSON.parse(localStorage.getItem(MANIFEST) ?? '[]')
    return Array.isArray(list) ? (list as Saved[]).filter((p) => p && typeof p.id === 'string' && typeof p.key === 'string') : []
  } catch {
    return []
  }
}

function writeManifest(list: Saved[]) {
  try {
    localStorage.setItem(MANIFEST, JSON.stringify(list))
  } catch { /* private mode: the wall is simply loaded again next time */ }
}

/** Pictures in memory by what they were drawn from, so a piece that did not change keeps its picture. */
const held = new Map<string, { image: string; aspect: number }>()

/** The wall of the last visit, shown at once from the browser's own store. */
async function showSaved(): Promise<void> {
  const saved = readManifest()
  const store = saved.length ? await keep() : null
  if (!store) return
  const pieces = await Promise.all(saved.map(async ({ key, ...rest }): Promise<GalleryPiece | null> => {
    try {
      const hit = await store.match(key)
      if (!hit) return null
      const image = URL.createObjectURL(await hit.blob())
      held.set(key, { image, aspect: rest.aspect })
      return { ...rest, image }
    } catch {
      return null
    }
  }))
  const list = pieces.filter((p): p is GalleryPiece => !!p)
  // Only while the fresh answer is not in yet: the catalog may have been quicker than the store.
  if (list.length && !state.pieces) set({ pieces: list })
}

// ---------- the fresh wall ----------

interface RawShowcase { id: number; image_url: string; title: string; description: string | null; order_type: string | null }

async function showcasePieces(): Promise<GalleryPiece[]> {
  let rows: RawShowcase[] = []
  try {
    rows = await api<RawShowcase[]>(`/catalog/showcase?limit=${WANTED}`, { auth: false })
  } catch {
    return []
  }
  const pieces = await Promise.all(rows.map(async (row): Promise<GalleryPiece | null> => {
    try {
      // Read as a file, so the 3D walk can use it as a texture. Its address is only good for an hour, so it is not kept.
      const res = await fetch(row.image_url)
      if (!res.ok) return null
      const small = await shrink(await res.blob())
      return {
        id: `showcase-${row.id}`, source: 'showcase', title: row.title, description: row.description,
        image: URL.createObjectURL(small.blob), aspect: small.aspect, tone: null,
        paper: null, pen: null, ink: null, inkHex: null, style: null, size: null,
      }
    } catch {
      return null
    }
  }))
  return pieces.filter((p): p is GalleryPiece => !!p)
}

async function refresh(): Promise<void> {
  const [posts, papers, templates] = await Promise.all([showcasePieces(), getPapers(), getTemplates()])
  const sheets: Paper[] = newest(real(papers)).slice(0, Math.max(0, WANTED - posts.length))
  const styles: Template[] = newest(real(templates))
  const plan = styles.length ? sheets.map((paper, i) => ({ paper, style: styles[i % styles.length], sample: SAMPLES[i % SAMPLES.length], turn: i })) : []
  const idOf = (p: (typeof plan)[number]) => `sample-${p.paper.id}`

  // The frames hang now, each with the picture it already had (from the last visit) or its sheet's colour.
  const before = new Map((state.pieces ?? []).map((p) => [p.id, p]))
  const skeleton: GalleryPiece[] = plan.map((p) => {
    const old = before.get(idOf(p))
    return {
      id: idOf(p), source: 'sample', title: p.sample.name, description: null,
      image: old?.image ?? null, aspect: old?.aspect ?? SHEET_ASPECT, tone: p.paper.toneHex,
      paper: p.paper.name, pen: old?.pen ?? null, ink: old?.ink ?? null, inkHex: old?.inkHex ?? null,
      style: p.style.name, size: p.paper.size,
    }
  })
  if (!posts.length && !skeleton.length) {
    if (!state.pieces) set({ failed: true })
    return
  }
  set({ pieces: [...posts, ...skeleton], failed: false })

  const store = await keep()
  const manifest: Saved[] = []
  const inkCache = new Map<number, Promise<Ink[]>>()
  const inksOf = (penId: number) => {
    if (!inkCache.has(penId)) inkCache.set(penId, getInks(penId).catch(() => []))
    return inkCache.get(penId)!
  }
  // The pens and inks of every piece first, all together: they are small, but they would wait in line behind the
  // pictures, which the backend draws one after the other.
  const chosen = await Promise.all(plan.map(async (p) => {
    try {
      const pens: Pen[] = newest(real(await getPens(p.paper.id)))
      const pen = pens.length ? pens[p.turn % pens.length] : null
      return { pen, ink: pickInk(pen ? newest(await inksOf(pen.id)) : [], p.paper, p.turn) }
    } catch {
      return { pen: null, ink: null }
    }
  }))
  const toKeep: { key: string; page: Blob }[] = []
  await inTurn(plan, async (p) => {
    const id = idOf(p)
    const { pen, ink } = chosen[p.turn]
    const facts = { pen: pen?.name ?? null, ink: ink?.name ?? null, inkHex: ink?.hex ?? null }
    const key = keyOf(p.style, p.sample, p.paper, pen, ink)

    let picture = held.get(key) ?? null
    if (!picture && store) {
      const hit = await store.match(key).catch(() => undefined)
      if (hit) {
        const image = URL.createObjectURL(await hit.blob())
        picture = { image, aspect: await aspectOf(image) }
      }
    }
    if (!picture) {
      const page = await fetchStyledPreview(
        p.style.id, p.sample.text, 'CENTER', Math.round(p.sample.mm * letterScale(p.paper.size)), new AbortController().signal,
        { vertical_align: 'MIDDLE' }, sheet(p.paper.size), { paperId: p.paper.id, penId: pen?.id ?? null, inkId: ink?.id ?? null },
      )
      // Shown as it came, at once; the smaller copy for the next visit is made after the wall is full (`toKeep`).
      const image = URL.createObjectURL(page)
      picture = { image, aspect: await aspectOf(image) }
      toKeep.push({ key, page })
    }
    held.set(key, picture)
    patch(id, { ...facts, ...picture })
    const done = state.pieces?.find((x) => x.id === id)
    if (done) { const { image: _image, ...rest } = done; manifest.push({ ...rest, key }) }
  })

  // A piece whose picture could not be drawn would be an empty frame for good: it leaves the wall.
  if (state.pieces) {
    const hung = state.pieces.filter((p) => !!p.image)
    if (hung.length) set({ pieces: hung })
    else set({ pieces: null, failed: true })
  }
  const order = new Map((state.pieces ?? []).map((p, i) => [p.id, i]))
  writeManifest(manifest.filter((m) => order.has(m.id)).sort((a, b) => order.get(a.id)! - order.get(b.id)!))
  // Now that nothing waits for it: the smaller copies, one at a time, into the browser's store.
  if (store) {
    for (const { key, page } of toKeep) {
      try {
        const small = await shrink(page)
        await store.put(key, new Response(small.blob, { headers: { 'Content-Type': small.blob.type } }))
      } catch { /* this picture is simply drawn again next time */ }
    }
  }
  // Pictures of materials that left the wall are dropped from the store.
  if (store) {
    const wanted = new Set(manifest.map((m) => new URL(m.key, location.origin).href))
    for (const req of await store.keys().catch(() => [])) if (!wanted.has(req.url)) void store.delete(req)
  }
}

let started = false

/** Asked once per visit, as early as the landing page is up. Safe to call again: it only starts over after a failure. */
export function startGallery(): void {
  if (started) return
  started = true
  void showSaved().catch(() => undefined)
  refresh().catch(() => {
      // The server was asleep or offline: a saved wall stays up; with nothing to show the next visit tries again.
      started = false
      if (!state.pieces) set({ failed: true })
    })
}
