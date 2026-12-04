import { X } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { useT, useTn } from '../../../../i18n'
import type { GalleryPiece } from '../../../../services/gallery'

/*
 * The walk into the gallery, between a click on the wall and the detail card: the pieces drift past in depth (WebGL,
 * cloth-like planes that bend with the scroll). It is not endless: after `STEPS` scroll gestures (wheel, swipe or arrow
 * keys) the chosen piece comes straight at the visitor, the screen brightens to white and `onDone` opens its card.
 * "Skip" goes there at once, Esc closes. Loaded lazily (it brings three.js); never shown with reduced motion or
 * without WebGL (`GalleryWall` goes straight to the card).
 */

const STEPS = 3
const VISIBLE = 12
const DEPTH = 50
const FADE = { inStart: 0.05, inEnd: 0.25, outStart: 0.4, outEnd: 0.43 }
const BLUR = { inStart: 0, inEnd: 0.1, outStart: 0.4, outEnd: 0.43, max: 8 }
const FINALE_MS = 1250

const VERTEX = `
  uniform float scrollForce;
  uniform float time;
  uniform float isHovered;
  varying vec2 vUv;
  void main() {
    vUv = uv;
    vec3 pos = position;
    float curveIntensity = scrollForce * 0.3;
    float distanceFromCenter = length(pos.xy);
    float curve = distanceFromCenter * distanceFromCenter * curveIntensity;
    float ripple1 = sin(pos.x * 2.0 + scrollForce * 3.0) * 0.02;
    float ripple2 = sin(pos.y * 2.5 + scrollForce * 2.0) * 0.015;
    float clothEffect = (ripple1 + ripple2) * abs(curveIntensity) * 2.0;
    float flagWave = 0.0;
    if (isHovered > 0.5) {
      float dampening = smoothstep(-0.5, 0.5, pos.x);
      flagWave = sin(pos.x * 3.0 + time * 8.0) * 0.1 * dampening + sin(pos.x * 5.0 + time * 12.0) * 0.03 * dampening;
    }
    pos.z -= (curve + clothEffect + flagWave);
    gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
  }
`
const FRAGMENT = `
  uniform sampler2D map;
  uniform float opacity;
  uniform float blurAmount;
  uniform float scrollForce;
  varying vec2 vUv;
  void main() {
    vec4 color = texture2D(map, vUv);
    if (blurAmount > 0.0) {
      vec2 texelSize = 1.0 / vec2(textureSize(map, 0));
      vec4 blurred = vec4(0.0);
      float total = 0.0;
      for (float x = -2.0; x <= 2.0; x += 1.0) {
        for (float y = -2.0; y <= 2.0; y += 1.0) {
          vec2 offset = vec2(x, y) * texelSize * blurAmount * 4.0;
          float weight = 1.0 / (1.0 + length(vec2(x, y)));
          blurred += texture2D(map, vUv + offset) * weight;
          total += weight;
        }
      }
      color = blurred / total;
    }
    color.rgb += vec3(abs(scrollForce) * 0.005);
    gl_FragColor = vec4(color.rgb, color.a * opacity);
  }
`

const material = () => new THREE.ShaderMaterial({
  transparent: true,
  depthWrite: false,
  uniforms: { map: { value: null }, opacity: { value: 0 }, blurAmount: { value: 0 }, scrollForce: { value: 0 }, time: { value: 0 }, isHovered: { value: 0 } },
  vertexShader: VERTEX,
  fragmentShader: FRAGMENT,
})

const ramp = (v: number, a: number, b: number) => Math.max(0, Math.min(1, (v - a) / (b - a)))

/** How visible a plane is along the depth (0 far away, 1 at the camera): it appears, stays, and is gone before it arrives. */
function fadeAt(n: number): number {
  if (n < FADE.inStart || FADE.outEnd < n) return 0
  if (n <= FADE.inEnd) return ramp(n, FADE.inStart, FADE.inEnd)
  if (FADE.outStart <= n) return 1 - ramp(n, FADE.outStart, FADE.outEnd)
  return 1
}

function blurAt(n: number): number {
  if (n <= BLUR.inEnd) return BLUR.max * (1 - ramp(n, BLUR.inStart, BLUR.inEnd))
  if (BLUR.outStart <= n) return BLUR.max * ramp(n, BLUR.outStart, BLUR.outEnd)
  return 0
}

export default function GalleryFlight({ pieces, index, onDone, onClose }: {
  pieces: GalleryPiece[]
  index: number
  onDone: () => void
  onClose: () => void
}) {
  const t = useT()
  const tn = useTn()
  const root = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const flash = useRef<HTMLDivElement>(null)
  const [steps, setSteps] = useState(0)
  const stepsRef = useRef(0)
  const kick = useRef<(force: number, counts: boolean) => void>(() => undefined)
  const done = useRef(onDone)
  done.current = onDone
  const closeIt = useRef(onClose)
  closeIt.current = onClose

  useEffect(() => {
    const host = root.current
    const view = canvas.current
    if (!host || !view) return
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    host.focus({ preventScroll: true })

    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ canvas: view, antialias: true, alpha: true })
    } catch {
      document.body.style.overflow = overflow
      done.current()
      return
    }
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1))
    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(55, 1, 0.1, 100)
    const resize = () => {
      renderer.setSize(host.clientWidth, host.clientHeight, false)
      camera.aspect = host.clientWidth / Math.max(1, host.clientHeight)
      camera.updateProjectionMatrix()
    }
    resize()
    window.addEventListener('resize', resize)

    const geometry = new THREE.PlaneGeometry(1, 1, 32, 32)
    const textures: (THREE.Texture | null)[] = pieces.map(() => null)
    const loader = new THREE.TextureLoader()
    loader.setCrossOrigin('anonymous')
    const usable = () => textures.map((tex, i) => (tex ? i : -1)).filter((i) => i >= 0)

    interface Plane { mesh: THREE.Mesh; mat: THREE.ShaderMaterial; z: number; image: number }
    const planes: Plane[] = []
    const scaleFor = (tex: THREE.Texture, mesh: THREE.Mesh) => {
      const img = tex.image as { width: number; height: number } | undefined
      const aspect = img && img.height ? img.width / img.height : 1
      if (aspect > 1) mesh.scale.set(2 * aspect, 2, 1)
      else mesh.scale.set(2, 2 / aspect, 1)
    }
    const dress = (plane: Plane) => {
      const list = usable()
      if (!list.length) return
      const tex = textures[list[plane.image % list.length]]
      if (!tex) return
      plane.mat.uniforms.map.value = tex
      scaleFor(tex, plane.mesh)
    }
    for (let i = 0; i < VISIBLE; i++) {
      const mat = material()
      const mesh = new THREE.Mesh(geometry, mat)
      // Golden-angle spread around the centre line, so the way ahead stays open.
      const ha = (i * 2.618) % (Math.PI * 2)
      const va = (i * 1.618 + Math.PI / 3) % (Math.PI * 2)
      mesh.position.x = (Math.sin(ha) * (i % 3) * 1.2 * 8) / 3
      mesh.position.y = (Math.cos(va) * ((i + 1) % 4) * 0.8 * 8) / 4
      mesh.visible = false
      scene.add(mesh)
      planes.push({ mesh, mat, z: ((DEPTH / VISIBLE) * i) % DEPTH, image: i })
    }
    // The chosen piece: it waits far away on the centre line and comes forward in the finale.
    const heroMat = material()
    const hero = new THREE.Mesh(geometry, heroMat)
    hero.visible = false
    hero.renderOrder = 10
    scene.add(hero)

    let alive = true
    pieces.forEach((piece, i) => {
      if (!piece.image) return // still being drawn: it is simply not among the planes
      loader.load(piece.image, (tex) => {
        if (!alive) { tex.dispose(); return }
        tex.minFilter = THREE.LinearMipmapLinearFilter
        tex.anisotropy = 4
        textures[i] = tex
        planes.forEach(dress)
        planes.forEach((p) => { p.mesh.visible = !!p.mat.uniforms.map.value })
        if (i === index) { heroMat.uniforms.map.value = tex; scaleFor(tex, hero) }
      }, undefined, () => undefined)
    })

    let velocity = 0
    let finale = 0 // the moment the finale started, 0 before
    let finished = false
    let raf = 0
    let last = performance.now()
    const clock = performance.now()

    kick.current = (force, counts) => {
      if (finale) return
      velocity += force
      if (!counts) return
      stepsRef.current += 1
      setSteps(stepsRef.current)
      if (stepsRef.current >= STEPS) finale = performance.now()
    }

    const frame = (now: number) => {
      raf = requestAnimationFrame(frame)
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      velocity += 0.3 * dt // the wall never stands still
      if (finale) velocity += 9 * dt
      velocity *= Math.pow(0.95, dt * 60)
      const time = (now - clock) / 1000
      const list = usable()

      for (const plane of planes) {
        let z = plane.z + velocity * dt * 10
        if (z >= DEPTH) { z -= DEPTH; plane.image += VISIBLE; if (list.length) dress(plane) }
        else if (z < 0) { z += DEPTH; plane.image = Math.max(0, plane.image - VISIBLE); if (list.length) dress(plane) }
        plane.z = z
        plane.mesh.position.z = z - DEPTH / 2
        const n = z / DEPTH
        const opacity = fadeAt(n)
        const blur = blurAt(n)
        const u = plane.mat.uniforms
        u.opacity.value = opacity * (finale ? 1 - ramp(now - finale, 0, FINALE_MS * 0.7) * 0.75 : 1)
        u.blurAmount.value = blur
        u.scrollForce.value = velocity
        u.time.value = time
      }

      if (finale) {
        const p = ramp(now - finale, 0, FINALE_MS)
        const eased = p * p * (3 - 2 * p)
        if (heroMat.uniforms.map.value) {
          hero.visible = true
          hero.position.set(0, 0, -24 + eased * 21.4)
          heroMat.uniforms.opacity.value = ramp(p, 0, 0.25)
          heroMat.uniforms.scrollForce.value = velocity * (1 - eased)
        }
        if (flash.current) flash.current.style.opacity = String(ramp(p, 0.55, 1))
        if (p >= 1 && !finished) {
          finished = true
          cancelAnimationFrame(raf)
          renderer.render(scene, camera)
          done.current()
          return
        }
      }
      renderer.render(scene, camera)
    }
    raf = requestAnimationFrame(frame)

    /*
     * One swipe on a trackpad sends a stream of wheel events, and macOS keeps sending them for a second or more after
     * the fingers left (inertia, each event smaller than the one before). The next swipe usually starts inside that
     * tail, so a pause between events is not a reliable sign of a new gesture. A swipe is counted when:
     * - the events start again after a pause (a mouse wheel notch, or a swipe after the tail died), or
     * - the size of the events jumps back up while the tail was dying (a new swipe on top of the inertia).
     * `STEP_GAP` keeps one long swipe from counting twice.
     */
    const STEP_GAP = 260
    let lastWheel = 0
    let lastCounted = -Infinity
    let lastSize = 0
    let lowest = Infinity // the smallest event since the last counted swipe: how far the tail has died
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const now = e.timeStamp
      const size = Math.abs(e.deltaY) * (e.deltaMode === 1 ? 16 : 1)
      const paused = now - lastWheel > 140
      if (paused) lowest = 0
      lowest = Math.min(lowest, size)
      const rising = size >= 4 && size > lastSize && size > lowest * 1.8 + 6
      const fresh = size > 1 && now - lastCounted > STEP_GAP && (paused || rising)
      lastWheel = now
      lastSize = size
      if (fresh) { lastCounted = now; lowest = size }
      kick.current(Math.max(-1.5, Math.min(1.5, e.deltaY * 0.01)), fresh)
    }
    let touchY = 0
    const onTouchStart = (e: TouchEvent) => { touchY = e.touches[0]?.clientY ?? 0 }
    const onTouchMove = (e: TouchEvent) => { e.preventDefault() }
    const onTouchEnd = (e: TouchEvent) => {
      const dy = touchY - (e.changedTouches[0]?.clientY ?? touchY)
      if (Math.abs(dy) > 28) kick.current(Math.sign(dy) * 3, true)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); closeIt.current(); return }
      if ((e.target as HTMLElement | null)?.closest?.('button')) return
      if (['ArrowDown', 'ArrowRight', 'PageDown', ' '].includes(e.key)) { e.preventDefault(); kick.current(2.4, true) }
      else if (['ArrowUp', 'ArrowLeft', 'PageUp'].includes(e.key)) { e.preventDefault(); kick.current(-2.4, true) }
    }
    host.addEventListener('wheel', onWheel, { passive: false })
    host.addEventListener('touchstart', onTouchStart, { passive: true })
    host.addEventListener('touchmove', onTouchMove, { passive: false })
    host.addEventListener('touchend', onTouchEnd)
    host.addEventListener('keydown', onKey)

    return () => {
      alive = false
      cancelAnimationFrame(raf)
      window.removeEventListener('resize', resize)
      host.removeEventListener('wheel', onWheel)
      host.removeEventListener('touchstart', onTouchStart)
      host.removeEventListener('touchmove', onTouchMove)
      host.removeEventListener('touchend', onTouchEnd)
      host.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
      textures.forEach((tex) => tex?.dispose())
      planes.forEach((p) => p.mat.dispose())
      heroMat.dispose()
      geometry.dispose()
      renderer.dispose()
    }
  }, [pieces, index])

  const piece = pieces[index]
  const name = piece.source === 'sample' ? tn(piece.title) : piece.title
  const left = Math.max(0, STEPS - steps)
  return (
    <div className="gf" ref={root} tabIndex={-1} role="dialog" aria-modal="true" aria-label={t('lp.gw.flightAria', { name })}>
      <canvas ref={canvas} className="gf-canvas" aria-hidden="true" />
      <p className="gf-title" aria-hidden="true">{name}</p>
      <div className="gf-foot">
        <p className="gf-hint" role="status">{left > 0 ? t('lp.gw.flightHint', { n: left }) : t('lp.gw.flightArrive')}</p>
        <div className="gf-dots" aria-hidden="true">
          {Array.from({ length: STEPS }, (_, i) => <i key={i} className={i < steps ? 'on' : undefined} />)}
        </div>
        <button type="button" className="gf-skip" onClick={() => onDone()}>{t('lp.gw.skip')}</button>
      </div>
      <button type="button" className="gf-close" aria-label={t('lp.gw.close')} title={t('lp.gw.close')} onClick={onClose}><X size={20} aria-hidden /></button>
      <div className="gf-flash" ref={flash} aria-hidden="true" />
    </div>
  )
}
