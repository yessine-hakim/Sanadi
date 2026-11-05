'use client'

import {
  Component,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
  type MutableRefObject,
  type ReactNode,
} from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { useGLTF } from '@react-three/drei'
import * as THREE from 'three'
import { cn } from '@/lib/utils'
import { SANADI_DEFAULT_AVATAR_PATH } from '@/lib/sanadi-avatars'
import type { AvatarEmotion, AvatarPhase } from '@/components/psychology/sanadi-avatar'

type Props = {
  active: boolean
  phase: AvatarPhase
  emotion: AvatarEmotion | null | undefined
  distressScore?: number | null
  variant?: 'inline' | 'overlay' | 'voiceHero'
  className?: string
  /** Same-origin or HTTPS `.glb` URL; when omitted, uses `NEXT_PUBLIC_SANADI_TALKINGHEAD_GLB` or bundled default. */
  glbUrl?: string | null
  /** Reply audio; its loudness opens the jaw while `phase` is 'speaking'. */
  analyser?: AnalyserNode | null
}

type StateBridge = { phase: AvatarPhase; emotion: AvatarEmotion | null; analyser: AnalyserNode | null }

// ─── ARKit morph name constants ───────────────────────────────────────────────

const M_JAW       = 'jawOpen'
const M_MOUTH     = 'mouthOpen'
const M_BLINK_L   = 'eyeBlinkLeft'
const M_BLINK_R   = 'eyeBlinkRight'
const M_SMILE_L   = 'mouthSmileLeft'
const M_SMILE_R   = 'mouthSmileRight'
const M_FROWN_L   = 'mouthFrownLeft'
const M_FROWN_R   = 'mouthFrownRight'
const M_BROW_UP_L = 'browOuterUpLeft'
const M_BROW_UP_R = 'browOuterUpRight'
const M_BROW_DN_L = 'browDownLeft'
const M_BROW_DN_R = 'browDownRight'
const M_BROW_INN  = 'browInnerUp'

const EMOTION_MORPHS: Record<NonNullable<AvatarEmotion>, Partial<Record<string, number>>> = {
  neutral:   {},
  happy:     { [M_SMILE_L]: 0.45, [M_SMILE_R]: 0.45, [M_BROW_UP_L]: 0.15, [M_BROW_UP_R]: 0.15 },
  anxious:   { [M_BROW_INN]: 0.35, [M_BROW_UP_L]: 0.20, [M_BROW_UP_R]: 0.20 },
  distressed:{ [M_BROW_DN_L]: 0.35, [M_BROW_DN_R]: 0.35, [M_FROWN_L]: 0.25, [M_FROWN_R]: 0.25, [M_BROW_INN]: 0.20 },
  depressed: { [M_BROW_DN_L]: 0.20, [M_BROW_DN_R]: 0.20, [M_FROWN_L]: 0.20, [M_FROWN_R]: 0.20 },
}
const EMOTION_KEYS = [M_SMILE_L, M_SMILE_R, M_FROWN_L, M_FROWN_R,
                      M_BROW_UP_L, M_BROW_UP_R, M_BROW_DN_L, M_BROW_DN_R, M_BROW_INN]

/** Avoid driving ARKit morphs on clothing/body LODs — wrong weights hide or crush the face. */
function isLikelyFacialMorphMesh(mesh: THREE.Mesh): boolean {
  const n = mesh.name.toLowerCase()
  if (/\b(?:body|torso|shirt|dress|coat|pant|leg|boot|hand|finger|belt|jewel)\b/i.test(mesh.name))
    return false
  const d = mesh.morphTargetDictionary
  if (!d) return false
  const keys = Object.keys(d)
  if (keys.includes(M_JAW) || keys.includes(M_MOUTH)) return true
  return /\b(?:head|face|wolf3d|teeth|tongue|eye|lip|lash|mouth|brow)\b/i.test(n)
}

function pickBodyAnimationClip(clips: THREE.AnimationClip[]): THREE.AnimationClip | null {
  if (!clips.length) return null
  const avoids = /t[\s_-]?pose|^bind|^rest$|reference|skin/i
  const pool = clips.filter(c => !avoids.test(c.name))
  const use = pool.length ? pool : clips
  const ranked = [...use].sort((a, b) => {
    const rank = (c: THREE.AnimationClip) =>
      (/idle/i.test(c.name) ? 5 : 0) +
      (/stand/i.test(c.name) ? 4 : 0) +
      (/breathing|breath/i.test(c.name) ? 3 : 0) +
      (/relax|neutral|conversation|talk/i.test(c.name) ? 2 : 0) -
      (/tpose|figure|still/i.test(c.name) ? 4 : 0)
    return rank(b) - rank(a)
  })
  return ranked[0] ?? null
}

/** `useGLTF` caches scenes; restore bind pose before each setup so Mixer / T-pose relax never stack. */
const AVATAR_BONE_REST = new WeakMap<
  THREE.Object3D,
  Map<string, { p: THREE.Vector3; q: THREE.Quaternion; s: THREE.Vector3 }>
>()

function ensureBoneBindSnapshot(scene: THREE.Object3D) {
  if (AVATAR_BONE_REST.has(scene)) return
  const map = new Map<string, { p: THREE.Vector3; q: THREE.Quaternion; s: THREE.Vector3 }>()
  scene.traverse((o) => {
    if (!(o instanceof THREE.Bone)) return
    map.set(o.uuid, { p: o.position.clone(), q: o.quaternion.clone(), s: o.scale.clone() })
  })
  AVATAR_BONE_REST.set(scene, map)
}

function restoreBoneBindSnapshot(scene: THREE.Object3D) {
  const map = AVATAR_BONE_REST.get(scene)
  if (!map) return
  scene.traverse((o) => {
    if (!(o instanceof THREE.Bone)) return
    const snap = map.get(o.uuid)
    if (!snap) return
    o.position.copy(snap.p)
    o.quaternion.copy(snap.q)
    o.scale.copy(snap.s)
  })
  scene.updateMatrixWorld(true)
}

/** Scale to ~1.72m tall, centre X/Z, feet on ground, refresh skinned bounds (fixes clipping / missing head). */
function normalizeAvatarScaleAndGround(scene: THREE.Object3D): number {
  scene.position.set(0, 0, 0)
  scene.rotation.set(0, 0, 0)
  scene.scale.set(1, 1, 1)
  scene.updateMatrixWorld(true)

  const box = new THREE.Box3().setFromObject(scene)
  if (box.isEmpty()) return 1.35

  const size = box.getSize(new THREE.Vector3())
  const centre = box.getCenter(new THREE.Vector3())
  scene.position.sub(centre)

  const targetH = 1.72
  const scale = size.y > 1e-4 ? targetH / size.y : 1
  scene.scale.setScalar(scale)

  scene.updateMatrixWorld(true)
  const box2 = new THREE.Box3().setFromObject(scene)
  scene.position.y -= box2.min.y

  scene.updateMatrixWorld(true)
  scene.traverse((o) => {
    if (o instanceof THREE.SkinnedMesh) {
      o.frustumCulled = false
      o.geometry?.computeBoundingBox()
      o.geometry?.computeBoundingSphere()
    }
  })

  scene.updateMatrixWorld(true)
  const box3 = new THREE.Box3().setFromObject(scene)
  const h = box3.max.y - box3.min.y
  const minY = box3.min.y
  const lookY = minY + h * 0.88
  return Number.isFinite(lookY) && lookY > 0 ? lookY : 1.38
}

// ─── Bone discovery ───────────────────────────────────────────────────────────

type BoneMap = {
  head: THREE.Bone|null; neck: THREE.Bone|null
  spine: THREE.Bone|null; chest: THREE.Bone|null
  leftEye: THREE.Bone|null; rightEye: THREE.Bone|null
  leftArm: THREE.Bone|null; rightArm: THREE.Bone|null
  leftFore: THREE.Bone|null; rightFore: THREE.Bone|null
}
const emptyBones = (): BoneMap => ({
  head:null, neck:null, spine:null, chest:null,
  leftEye:null, rightEye:null,
  leftArm:null, rightArm:null, leftFore:null, rightFore:null,
})

function discoverBones(root: THREE.Object3D): BoneMap {
  const b = emptyBones()
  root.traverse((n) => {
    if (!(n instanceof THREE.Bone)) return
    const lo = n.name.toLowerCase()
    if (!b.head && !/forehead/i.test(lo)) {
      if (/(^|:|\.|\/)head$/i.test(n.name) || /^head$/i.test(n.name.trim())) b.head = n
    }
    if (!b.neck && /\bneck\b/i.test(lo) && !/tie/i.test(lo)) b.neck = n
    if (!b.spine && /(^|:|\/)spine$/i.test(n.name.trim())) b.spine = n
    if (!b.chest && /(spine[12]|spine_?2|spine\.?00[23]|chest|thorax|upperchest)/i.test(lo)) b.chest = n
    if (!b.leftEye && /(left[^a-z]*eye|eye[^a-z]*left|\.l[^a-z]*eye|_l_eye|lefteye)/i.test(lo)) b.leftEye = n
    if (!b.rightEye && /(right[^a-z]*eye|eye[^a-z]*right|\.r[^a-z]*eye|_r_eye|righteye)/i.test(lo)) b.rightEye = n
    if (!b.leftArm && /(leftarm|left_arm|arm\.l|upperarm_l|upper_arm_l|shoulder_l|leftshoulder)/i.test(lo) && !/fore|lower|twist|ik/i.test(lo))
      b.leftArm = n
    if (!b.rightArm && /(rightarm|right_arm|arm\.r|upperarm_r|upper_arm_r|shoulder_r|rightshoulder)/i.test(lo) && !/fore|lower|twist|ik/i.test(lo))
      b.rightArm = n
    if (!b.leftFore && /(left.*fore|fore.*left|forearm.*l|lowerarm.*l|hand_l)/i.test(lo)) b.leftFore = n
    if (!b.rightFore && /(right.*fore|fore.*right|forearm.*r|lowerarm.*r|hand_r)/i.test(lo)) b.rightFore = n
  })
  return b
}

// ─── Error boundary ───────────────────────────────────────────────────────────

class AvatarErrorBoundary extends Component<
  { children: ReactNode; onError: (m: string) => void },
  { failed: boolean }
> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch(e: Error) { this.props.onError(e.message) }
  render() { return this.state.failed ? null : this.props.children }
}

// ─── R3F scene ────────────────────────────────────────────────────────────────

type SceneProps = {
  stateRef: MutableRefObject<StateBridge>
  glbUrl: string
  onLoad: () => void
}

function AvatarScene({ stateRef, glbUrl, onLoad }: SceneProps) {
  const { scene, animations = [] } = useGLTF(glbUrl)
  const { camera } = useThree()

  const meshesRef            = useRef<THREE.Mesh[]>([])
  const bonesRef             = useRef<BoneMap>(emptyBones())
  const baseRotsRef          = useRef<Map<THREE.Bone, THREE.Euler>>(new Map())
  const mixerRef             = useRef<THREE.AnimationMixer | null>(null)
  const skeletalDriverRef    = useRef(false)

  useEffect(() => {
    restoreBoneBindSnapshot(scene)
    ensureBoneBindSnapshot(scene)

    const meshes: THREE.Mesh[] = []

    const lookY = normalizeAvatarScaleAndGround(scene)

    scene.traverse((node) => {
      if (node instanceof THREE.Mesh && node.morphTargetDictionary && node.morphTargetInfluences) {
        if (isLikelyFacialMorphMesh(node)) node.morphTargetInfluences.fill(0)
        meshes.push(node)
      }
    })
    meshesRef.current = meshes

    const bones = discoverBones(scene)
    bonesRef.current = bones
    const rots = new Map<THREE.Bone, THREE.Euler>()
    for (const bone of Object.values(bones)) {
      if (bone) rots.set(bone, bone.rotation.clone())
    }
    baseRotsRef.current = rots

    const clip = pickBodyAnimationClip(animations)

    // Soft A-pose when the file has no animation (bind pose is often a harsh T-pose).
    if (!clip && bones.leftArm && bones.rightArm) {
      const soft = 0.11
      bones.leftArm.rotation.x += soft
      bones.rightArm.rotation.x += soft
      rots.set(bones.leftArm, bones.leftArm.rotation.clone())
      rots.set(bones.rightArm, bones.rightArm.rotation.clone())
    }

    mixerRef.current?.stopAllAction()
    mixerRef.current = null
    skeletalDriverRef.current = false
    if (clip) {
      const mixer = new THREE.AnimationMixer(scene)
      mixerRef.current = mixer
      const action = mixer.clipAction(clip)
      action.reset()
      action.setLoop(THREE.LoopRepeat, Infinity)
      action.clampWhenFinished = false
      action.play()
      skeletalDriverRef.current = true
    }

    scene.updateMatrixWorld(true)
    const fitBox = new THREE.Box3().setFromObject(scene)
    const fitSize = fitBox.getSize(new THREE.Vector3())
    const dist = Math.max(1.02, lookY * 0.66, fitSize.x * 0.5, fitSize.z * 0.55)

    camera.near = 0.06
    camera.far = 80
    const camY = lookY * 0.97
    camera.position.set(0, camY, dist)
    camera.lookAt(0, camY, 0)
    camera.updateProjectionMatrix()

    onLoad()
    return () => {
      mixerRef.current?.stopAllAction()
      mixerRef.current = null
      skeletalDriverRef.current = false
      restoreBoneBindSnapshot(scene)
    }
  }, [scene, animations, camera, onLoad])

  // Per-frame animation refs
  const blinkTimer    = useRef(Math.random() * 3)
  const blinkPhase    = useRef(0)
  const eyeTimer      = useRef(3 + Math.random() * 3)
  const eyeState      = useRef<'camera'|'away'>('camera')
  const eyeTargH      = useRef(0)
  const eyeTargV      = useRef(0)
  const eyeCurrH      = useRef(0)
  const eyeCurrV      = useRef(0)
  const timeAcc       = useRef(0)
  const jawCurr       = useRef(0)
  const waveBuf       = useRef<Uint8Array<ArrayBuffer> | null>(null)

  useFrame((_, dt) => {
    mixerRef.current?.update(dt)

    timeAcc.current += dt
    const t   = timeAcc.current
    const sb  = stateRef.current
    const meshes   = meshesRef.current
    const bones    = bonesRef.current
    const baseRots = baseRotsRef.current
    const skeletal = skeletalDriverRef.current

    // ── Blink ─────────────────────────────────────────────────────────
    blinkTimer.current += dt
    if (blinkTimer.current >= 3.6 + Math.sin(t * 0.29) * 1.2) {
      blinkTimer.current = 0; blinkPhase.current = 1
    }
    let blinkV = 0
    if (blinkPhase.current > 0) {
      blinkPhase.current = Math.max(0, blinkPhase.current - dt * 10)
      blinkV = blinkPhase.current
    }

    // ── Eye state machine ─────────────────────────────────────────────
    eyeTimer.current -= dt
    if (eyeTimer.current <= 0) {
      if (eyeState.current === 'camera') {
        eyeState.current = 'away'
        eyeTimer.current = 0.25 + Math.random() * 0.55
        eyeTargH.current = (Math.random() - 0.5) * 0.32
        eyeTargV.current = -Math.random() * 0.10
        if (blinkPhase.current <= 0) blinkPhase.current = 1   // blink on look-away
      } else {
        eyeState.current = 'camera'
        eyeTargH.current = 0; eyeTargV.current = 0
        // More look-away when thinking
        eyeTimer.current = sb.phase === 'thinking'
          ? 1.2 + Math.random() * 2.0
          : 2.5 + Math.random() * 3.5
      }
    }
    eyeCurrH.current = THREE.MathUtils.lerp(eyeCurrH.current, eyeTargH.current, 0.07)
    eyeCurrV.current = THREE.MathUtils.lerp(eyeCurrV.current, eyeTargV.current, 0.07)

    // ── Emotion morphs ────────────────────────────────────────────────
    const emotMorphs = EMOTION_MORPHS[sb.emotion ?? 'neutral'] ?? {}

    // ── Jaw from reply loudness (RMS of the waveform, centred on 128) ──
    let jawTarget = 0
    if (sb.phase === 'speaking' && sb.analyser) {
      const a = sb.analyser
      if (waveBuf.current?.length !== a.fftSize) waveBuf.current = new Uint8Array(a.fftSize)
      const buf = waveBuf.current
      a.getByteTimeDomainData(buf)
      let sum = 0
      for (const v of buf) { const x = (v - 128) / 128; sum += x * x }
      jawTarget = Math.min(1, Math.sqrt(sum / buf.length) * 4)
    }
    jawCurr.current = THREE.MathUtils.lerp(jawCurr.current, jawTarget, 0.35)

    // ── Apply to facial morph meshes only (body meshes may reuse ARKit names with different semantics) ──
    for (const mesh of meshes) {
      if (!isLikelyFacialMorphMesh(mesh)) continue
      const dict = mesh.morphTargetDictionary!
      const inf  = mesh.morphTargetInfluences!

      // Blink
      const bli = dict[M_BLINK_L]; if (bli !== undefined) inf[bli] = blinkV
      const bri = dict[M_BLINK_R]; if (bri !== undefined) inf[bri] = blinkV

      const jaw = dict[M_JAW]; if (jaw !== undefined) inf[jaw] = jawCurr.current
      // Some GLBs only have mouthOpen: drive it fully there, lightly alongside jawOpen.
      const mo = dict[M_MOUTH]; if (mo !== undefined) inf[mo] = jawCurr.current * (jaw === undefined ? 1 : 0.3)

      // Emotion expression — very slow lerp for natural transitions
      for (const key of EMOTION_KEYS) {
        const idx = dict[key]; if (idx === undefined) continue
        inf[idx] = THREE.MathUtils.lerp(inf[idx]!, emotMorphs[key] ?? 0, 0.018)
      }
    }

    // ── Eye bones (skip when a skeletal clip drives the skeleton) ───────────────────
    if (!skeletal) {
      const applyEye = (bone: THREE.Bone | null) => {
        if (!bone) return
        const base = baseRots.get(bone)
        bone.rotation.y = THREE.MathUtils.lerp(bone.rotation.y, (base?.y ?? 0) + eyeCurrH.current, 0.12)
        bone.rotation.x = THREE.MathUtils.lerp(bone.rotation.x, (base?.x ?? 0) + eyeCurrV.current, 0.12)
      }
      applyEye(bones.leftEye); applyEye(bones.rightEye)
    }

    if (skeletal) {
      scene.rotation.y = THREE.MathUtils.lerp(scene.rotation.y, 0, 0.04)
    }

    if (!skeletal) {
      if (bones.head) {
        const base = baseRots.get(bones.head)
        bones.head.rotation.x = (base?.x ?? 0) + Math.sin(t * 0.52) * 0.020 + eyeCurrV.current * 0.30
        bones.head.rotation.y = (base?.y ?? 0) + eyeCurrH.current * 0.42
        bones.head.rotation.z = (base?.z ?? 0) + Math.sin(t * 0.37) * 0.013
      } else if (bones.neck) {
        const base = baseRots.get(bones.neck)
        bones.neck.rotation.x = (base?.x ?? 0) + Math.sin(t * 0.52) * 0.013
        bones.neck.rotation.y = (base?.y ?? 0) + eyeCurrH.current * 0.30
      }

      const sb2 = bones.chest ?? bones.spine
      if (sb2) {
        const base = baseRots.get(sb2)
        sb2.rotation.x = (base?.x ?? 0) + Math.sin(t * 0.27) * 0.005
        sb2.rotation.z = (base?.z ?? 0) + Math.sin(t * 0.28) * 0.003
      }

      // Arms ease back to their rest pose
      const applyArm = (bone: THREE.Bone | null) => {
        if (!bone) return
        const base = baseRots.get(bone)
        bone.rotation.x = THREE.MathUtils.lerp(bone.rotation.x, base?.x ?? 0, 0.03)
        bone.rotation.z = THREE.MathUtils.lerp(bone.rotation.z, base?.z ?? 0, 0.03)
      }
      applyArm(bones.leftArm); applyArm(bones.rightArm)
      applyArm(bones.leftFore); applyArm(bones.rightFore)

      if (!bones.head && !bones.neck) {
        scene.rotation.y = Math.sin(t * 0.38) * 0.028 + Math.sin(t * 0.71) * 0.010
      }
    }
  })

  return (
    <>
      <ambientLight intensity={2.85} color={0xf4f6fa} />
      <directionalLight position={[1.2, 2.5, 1.8]} intensity={20} color={0xb8bdd4} />
      <directionalLight position={[-0.8, 1.2, 0.5]} intensity={6} color={0xd0d8f0} />
      <primitive object={scene} />
    </>
  )
}

useGLTF.preload(SANADI_DEFAULT_AVATAR_PATH)

function resolveTalkingHeadGlb(override?: string | null): string {
  const o = override?.trim()
  if (o) return o
  if (typeof process !== 'undefined') {
    const e = process.env.NEXT_PUBLIC_SANADI_TALKINGHEAD_GLB?.trim()
    if (e) return e
  }
  return SANADI_DEFAULT_AVATAR_PATH
}

// ─── Outer component ──────────────────────────────────────────────────────────

export function SanadiTalkingHead({
  active, phase, emotion, distressScore: _ds, variant = 'overlay', className, glbUrl: glbUrlProp, analyser,
}: Props) {
  const [sceneReady, setSceneReady] = useState(false)
  const [sceneError, setSceneError] = useState<string | null>(null)
  const glbUrl = resolveTalkingHeadGlb(glbUrlProp)

  const stateBridge = useRef<StateBridge>({ phase: 'idle', emotion: null, analyser: null })

  // Keep state bridge in sync without re-rendering the Canvas
  useEffect(() => { stateBridge.current.phase = phase }, [phase])
  useEffect(() => { stateBridge.current.emotion = emotion ?? null }, [emotion])
  useEffect(() => { stateBridge.current.analyser = analyser ?? null }, [analyser])

  const onSceneLoad = useCallback(() => setSceneReady(true), [])

  useEffect(() => {
    setSceneReady(false)
    setSceneError(null)
  }, [glbUrl])

  useEffect(() => {
    if (!active) { setSceneReady(false); setSceneError(null) }
  }, [active])

  if (!active) return null

  const sizeCls =
    variant === 'voiceHero'
      ? 'h-[min(58svh,36rem)] w-[min(92vw,28rem)] max-h-[60vh]'
      : variant === 'overlay'
        ? 'h-[min(28rem,88vw)] w-[min(24rem,92vw)]'
        : 'h-[min(20rem,65vw)] w-[min(18rem,70vw)]'

  const phaseLabel = phase === 'listening' ? 'Sanadi is listening'
    : phase === 'thinking' ? 'Sanadi is thinking'
    : phase === 'speaking' ? 'Sanadi is speaking'
    : 'Sanadi companion'

  return (
    <section
      className={cn('relative flex flex-col items-center outline-none', className)}
      role="application"
      aria-label="3D voice companion avatar"
      aria-labelledby="sanadi-r3f-label"
    >
      <span id="sanadi-r3f-label" className="sr-only">
        {phaseLabel}. Non-photorealistic companion visualization.
      </span>
      <div
        className={cn(
          variant === 'voiceHero'
            ? 'relative overflow-hidden rounded-3xl bg-muted/15'
            : 'relative overflow-hidden rounded-[2rem] bg-gradient-to-b from-card/90 to-muted/50 shadow-[0_26px_56px_-22px_rgb(31_111_120/0.22)] ring-2 ring-primary/25 ring-offset-2 ring-offset-background',
          sizeCls,
        )}
      >
        <AvatarErrorBoundary key={glbUrl} onError={setSceneError}>
          <Canvas
            key={glbUrl}
            className="h-full w-full"
            camera={{ position: [0, 1.5, 0.85], fov: 45 }}
            gl={{ antialias: true, alpha: true }}
            onCreated={({ camera }) => camera.lookAt(0, 1.5, 0)}
          >
            <Suspense fallback={null}>
              <AvatarScene
                stateRef={stateBridge}
                glbUrl={glbUrl}
                onLoad={onSceneLoad}
              />
            </Suspense>
          </Canvas>
        </AvatarErrorBoundary>

        {!sceneReady && !sceneError && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-background/40 px-6 text-center text-xs leading-relaxed text-muted-foreground">
            Preparing calming companion avatar…
          </div>
        )}
        {sceneError && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-background/40 px-6 text-center text-xs leading-relaxed text-muted-foreground">
            Companion model could not load ({sceneError.slice(0, 140)}). Set
            NEXT_PUBLIC_SANADI_TALKINGHEAD_GLB to a custom HTTPS GLB.
          </div>
        )}
      </div>
    </section>
  )
}
