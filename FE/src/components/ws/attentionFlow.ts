import { useSyncExternalStore } from 'react'

/**
 * The Manager's "handle now" walk through what needs attention (dashboard banner): the list of steps as it was when the
 * walk started, and where the Manager is in it. Kept for the tab (sessionStorage) so a reload or a page change keeps it;
 * a new walk from the dashboard replaces it. The steps are screens, not orders: each opens where that work is done.
 */
export interface FlowStep {
  title: string
  to: string
  tone: 'bad' | 'warn'
}
export interface Flow {
  steps: FlowStep[]
  at: number
}

const KEY = 'aivhrs-mgr-flow'
const listeners = new Set<() => void>()
let cached: { raw: string | null; flow: Flow | null } = { raw: null, flow: null }

function read(): Flow | null {
  let raw: string | null = null
  try {
    raw = sessionStorage.getItem(KEY)
  } catch {
    return null
  }
  if (raw === cached.raw) return cached.flow
  let flow: Flow | null = null
  try {
    const f = raw ? (JSON.parse(raw) as Flow) : null
    flow = f && Array.isArray(f.steps) && f.steps.length && f.at >= 0 && f.at < f.steps.length ? f : null
  } catch {
    flow = null
  }
  cached = { raw, flow }
  return flow
}

function write(flow: Flow | null) {
  try {
    if (flow) sessionStorage.setItem(KEY, JSON.stringify(flow))
    else sessionStorage.removeItem(KEY)
  } catch {
    // Storage blocked: the walk simply does not survive a page change.
  }
  listeners.forEach((l) => l())
}

export const startFlow = (steps: FlowStep[]) => write(steps.length ? { steps, at: 0 } : null)
export const goToStep = (at: number) => {
  const f = read()
  if (f && at >= 0 && at < f.steps.length) write({ ...f, at })
}
export const endFlow = () => write(null)

export const useFlow = () =>
  useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l) }, read, () => null)
