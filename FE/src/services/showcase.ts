import { api } from './api'

/**
 * Showcase posts of the home page, workshop side (Staff and Manager; `BE/docs/FE_API_GUIDE.md` 7o and 7o-2).
 * A photo of a customer's order can be posted only while that customer allows it (`PUT /orders/{id}/showcase-consent`,
 * customer side in `services/orders.ts`): the backend lists those photos as candidates and copies the chosen one into the
 * showcase store, so the post keeps its picture after the customer's photos are deleted. The public list
 * (`GET /catalog/showcase`) names no order, customer or code.
 */

export type ShowcaseOrderType = 'OT1_COPY_RESTORE' | 'OT2_LEARNED_STYLE' | 'OT3_TEMPLATE'

export interface ShowcaseCandidate {
  photoId: number
  orderId: number
  orderCode: string
  orderType: ShowcaseOrderType
  kind: string
  /** Signed link, good for an hour. */
  url: string | null
  takenAt: string
  consentAt: string | null
  /** Posts already copied from this photo (empty: not posted). */
  postIds: number[]
}

export interface ShowcasePost {
  id: number
  imageUrl: string | null
  /** What the customer sent (their sketch in the order's paper, pen and ink), which the home page hangs; `imageUrl` (the QC photo) is then the real piece. */
  sketchUrl: string | null
  title: string
  description: string | null
  orderType: ShowcaseOrderType | null
  sortOrder: number
  visible: boolean
  createdAt: string
  updatedAt: string
  /** The order the photo comes from; null: a picture the workshop uploaded itself. */
  orderId: number | null
  sourcePhotoId: number | null
}

interface RawCandidate {
  photo_id: number; order_id: number; order_code: string; order_type: ShowcaseOrderType; kind: string; url: string | null
  taken_at: string; consent_at: string | null; post_ids: number[]
}
interface RawPost {
  id: number; image_url: string | null; sketch_url?: string | null; title: string; description: string | null; order_type: ShowcaseOrderType | null
  sort_order: number; is_visible: boolean; created_at: string; updated_at: string; order_id?: number | null; source_photo_id?: number | null
}

const toPost = (r: RawPost): ShowcasePost => ({
  id: r.id, imageUrl: r.image_url, sketchUrl: r.sketch_url ?? null, title: r.title, description: r.description, orderType: r.order_type, sortOrder: r.sort_order,
  visible: r.is_visible, createdAt: r.created_at, updatedAt: r.updated_at, orderId: r.order_id ?? null, sourcePhotoId: r.source_photo_id ?? null,
})

/** `GET /workshop/showcase/candidates`: QC-passed photos of accepted orders whose customer allows the home page, newest first. */
export async function showcaseCandidates(beforeId?: number | null, limit = 30): Promise<{ items: ShowcaseCandidate[]; nextBeforeId: number | null }> {
  const q = new URLSearchParams({ limit: String(limit) })
  if (beforeId) q.set('before_id', String(beforeId))
  const r = await api<{ items: RawCandidate[]; next_before_id: number | null }>(`/workshop/showcase/candidates?${q}`)
  return {
    items: r.items.map((c) => ({
      photoId: c.photo_id, orderId: c.order_id, orderCode: c.order_code, orderType: c.order_type, kind: c.kind, url: c.url,
      takenAt: c.taken_at, consentAt: c.consent_at, postIds: c.post_ids ?? [],
    })),
    nextBeforeId: r.next_before_id,
  }
}

/** `GET /workshop/showcase`: every post, hidden ones included. */
export const showcasePosts = async (): Promise<ShowcasePost[]> => (await api<RawPost[]>('/workshop/showcase')).map(toPost)

export interface PostFields {
  title: string
  description: string | null
  visible: boolean
  sortOrder: number
}

/** `POST /workshop/showcase/from-photo`: the backend copies the photo (WebP, EXIF removed) into a new post. */
export const postFromPhoto = async (photoId: number, f: PostFields): Promise<ShowcasePost> =>
  toPost(await api<RawPost>('/workshop/showcase/from-photo', {
    method: 'POST',
    body: { photo_id: photoId, title: f.title, description: f.description, is_visible: f.visible, sort_order: f.sortOrder },
  }))

/** `PATCH /workshop/showcase/{id}`: only the fields sent change. Showing a post whose customer withdrew: 409 `SHOWCASE_CONSENT_REQUIRED`. */
export const updatePost = async (id: number, f: Partial<PostFields>): Promise<ShowcasePost> => {
  const body: Record<string, unknown> = {}
  if (f.title !== undefined) body.title = f.title
  if (f.description !== undefined) body.description = f.description
  if (f.visible !== undefined) body.is_visible = f.visible
  if (f.sortOrder !== undefined) body.sort_order = f.sortOrder
  return toPost(await api<RawPost>(`/workshop/showcase/${id}`, { method: 'PATCH', body }))
}

/** `DELETE /workshop/showcase/{id}`: the post and its copied picture are deleted. */
export const deletePost = async (id: number): Promise<void> => { await api(`/workshop/showcase/${id}`, { method: 'DELETE' }) }
