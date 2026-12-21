import { useEffect, useRef, useState } from 'react'
import { useLang } from '../../i18n'

import { GOOGLE_CLIENT_ID } from '../../services/google'

interface Gis {
  accounts: {
    id: {
      initialize: (o: { client_id: string; callback: (r: { credential?: string }) => void; ux_mode?: string }) => void
      renderButton: (el: HTMLElement, o: Record<string, unknown>) => void
      cancel?: () => void
      disableAutoSelect?: () => void
    }
  }
}

const SRC = 'https://accounts.google.com/gsi/client'
let loading: Promise<Gis> | null = null

function loadGis(): Promise<Gis> {
  const have = (window as unknown as { google?: Gis }).google
  if (have?.accounts) return Promise.resolve(have)
  loading ??= new Promise<Gis>((resolve, reject) => {
    const s = document.createElement('script')
    s.src = SRC
    s.async = true
    const fail = () => {
      loading = null
      reject(new Error('GOOGLE_UNAVAILABLE'))
    }
    // A script that loads but defines no `google.accounts` (a blocked or stubbed address) is as good as none.
    s.onload = () => {
      const g = (window as unknown as { google?: Gis }).google
      if (g?.accounts) resolve(g)
      else fail()
    }
    s.onerror = fail
    document.head.appendChild(s)
  })
  return loading
}

/**
 * Google Identity Services keeps ONE callback per page: `initialize` is called once, and the credential goes to the button
 * mounted last that is still on the page (the sign-in and register forms each have one). Calling `initialize` again on every
 * render or resize could leave the credential with a form that was gone, and a click then did nothing.
 */
type Handler = { token: (idToken: string) => void }
const handlers: Handler[] = []
let initialized = false
/** Set by a click on a button, cleared when Google hands back a credential. */
let waiting: (() => void) | null = null

function ensureInit(g: Gis) {
  if (initialized) return
  initialized = true
  g.accounts.id.initialize({
    client_id: GOOGLE_CLIENT_ID,
    callback: (r) => {
      waiting = null
      if (r.credential) handlers[handlers.length - 1]?.token(r.credential)
    },
  })
}

/** How long after a click the button waits, page in front, before it says Google did not answer and draws itself again. */
const NO_REPLY_MS = 12_000

/**
 * "Continue with Google" using Google Identity Services. Google hands back an ID token (`credential`) which the backend
 * verifies at `POST /auth/google`; the page never sends a self-declared email or name.
 * `onNoReply`: the button was pressed but Google gave nothing back (a popup that was blocked or closed, a browser sign-in
 * dialog that failed silently). The button is drawn again so the next press starts clean.
 */
export default function GoogleButton({ onToken, onError, onNoReply, disabled }: {
  onToken: (idToken: string) => void
  onError: () => void
  onNoReply?: () => void
  disabled?: boolean
}) {
  const host = useRef<HTMLDivElement>(null)
  const lang = useLang()
  const cb = useRef(onToken)
  const fail = useRef(onError)
  const stuck = useRef(onNoReply)
  useEffect(() => {
    cb.current = onToken
    fail.current = onError
    stuck.current = onNoReply
  })
  const [width, setWidth] = useState(0)
  const [round, setRound] = useState(0)
  const redraws = useRef(0)

  // This button receives the credential while it is the last one mounted.
  useEffect(() => {
    const me: Handler = { token: (t) => cb.current(t) }
    handlers.push(me)
    return () => {
      const i = handlers.indexOf(me)
      if (i >= 0) handlers.splice(i, 1)
    }
  }, [])

  useEffect(() => {
    const el = host.current
    if (!el) return
    // A dialog is initially hidden; observe it so opening it supplies the real width.
    const measure = () => setWidth(Math.min(400, Math.floor(el.getBoundingClientRect().width)))
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    measure()
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID || !host.current || !width) return
    const el = host.current
    let dead = false
    let timer = 0
    loadGis().then((g) => {
      if (dead) return
      ensureInit(g)
      el.replaceChildren()
      g.accounts.id.renderButton(el, {
        type: 'standard', theme: 'outline', size: 'large', shape: 'pill', text: 'continue_with', width, locale: lang,
        click_listener: () => {
          window.clearInterval(timer)
          const done = () => window.clearInterval(timer)
          waiting = done
          let quiet = 0
          // Count only the time the page is in front: while Google's popup or the browser's own dialog has the focus the
          // person is still choosing an account.
          timer = window.setInterval(() => {
            if (dead || waiting !== done) return window.clearInterval(timer)
            quiet = document.visibilityState === 'visible' && document.hasFocus() ? quiet + 500 : 0
            if (quiet < NO_REPLY_MS) return
            window.clearInterval(timer)
            waiting = null
            g.accounts.id.cancel?.()
            stuck.current?.()
            setRound((n) => n + 1)
          }, 500)
        },
      })
      // Google draws a stand-in button in this page and lays its own frame over it; only the frame signs in. When the frame
      // did not load (seen 2026-12-07: it stayed 0 x 0 and a press did nothing), a press lands on the stand-in, which is in
      // this page, so it is heard here: draw the button again and say so.
      el.addEventListener('click', pressedStandIn)
      // Without a press: a frame still empty after a few seconds is drawn again, twice at most.
      check = window.setTimeout(() => {
        const frame = el.querySelector('iframe')
        if (dead || (frame && frame.getBoundingClientRect().width > 0) || redraws.current >= 2) return
        redraws.current++
        setRound((n) => n + 1)
      }, 5000)
    }, () => fail.current())
    let check = 0
    const pressedStandIn = () => {
      if (dead) return
      stuck.current?.()
      setRound((n) => n + 1)
    }
    return () => {
      dead = true
      window.clearInterval(timer)
      window.clearTimeout(check)
      el.removeEventListener('click', pressedStandIn)
    }
  }, [width, lang, round])

  if (!GOOGLE_CLIENT_ID) return null
  // Google's light iframe needs a matching color scheme to keep its outside corners transparent.
  return <div ref={host} style={{ colorScheme: 'light', display: 'flex', justifyContent: 'center', minHeight: 44, opacity: disabled ? 0.5 : 1, pointerEvents: disabled ? 'none' : undefined }} />
}
