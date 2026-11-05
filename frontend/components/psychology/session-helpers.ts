import type { PsychologyMessageResult } from '@/lib/psychology-api'
import { getApiUrls } from '@/lib/auth'

/** Matches FastAPI SessionStartRequest.preferred_language. */
export type PreferredSessionLang = 'mixed' | 'en' | 'fr' | 'ar'

export const SANADI_PREF_LANG_KEY = 'sanadi_pref_lang'
export const SANADI_PREF_AVATAR_KEY = 'sanadi_pref_avatar_path'
export const SANADI_PREF_SPEAK_KEY = 'sanadi_pref_speak_replies'

export function coercePreferredLang(raw: string | null): PreferredSessionLang {
  if (raw === 'en' || raw === 'fr' || raw === 'ar' || raw === 'mixed') return raw
  return 'mixed'
}

export type LiveEmotion = {
  label: 'neutral' | 'happy' | 'anxious' | 'distressed' | 'depressed'
  confidence: number
  distress_score: number
  timestamp: string
}

export function pct01(n: number | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '—'
  return `${Math.round(Math.max(0, Math.min(1, n)) * 100)}%`
}

/** Client-side snapshots sent with last therapy message (+ speech/STT/audio flags). */
export type RecognitionSentHints = {
  face: { label: string; confidence: number } | null
  speech: { label: string; confidence: number } | null
  text: { label: string; confidence: number } | null
  transcriptSnippet: string | null
  speechAudioIncluded: boolean
  speechAudioBase64Chars: number | null
}

export function clipSnippet(s: string | null | undefined, max = 140): string | null {
  const t = (s ?? '').trim()
  if (!t) return null
  if (t.length <= max) return t
  return `${t.slice(0, Math.max(0, max - 1))}…`
}

export type ChatEntry = {
  id: string
  role: 'patient' | 'assistant'
  content: string
  createdAt: string
  /** 'error' is a local failure notice: shown as text, never spoken. */
  kind?: 'text' | 'thought_record' | 'error'
  /** Detected language of an assistant reply, used to speak it. */
  language?: string
}
export type ThoughtRecord = {
  event: string
  thought: string
  feeling: string
  reframe: string
}

export function resolveProfilePhotoUrl(raw: string | null | undefined): string | null {
  if (!raw?.trim()) return null
  const t = raw.trim()
  if (t.startsWith('http://') || t.startsWith('https://')) return t
  const { django } = getApiUrls()
  const base = django.replace(/\/$/, '')
  if (t.startsWith('/')) return `${base}${t}`
  return `${base}/${t.replace(/^\/+/, '')}`
}

export function inferSpeechEmotionFromText(text: string): { label: LiveEmotion['label']; confidence: number } | null {
  const lower = text.toLowerCase()
  if (!lower.trim()) return null
  if (/(suicide|kill myself|end my life|hopeless|worthless|ma nhebch n3ich|منهار|بلا أمل)/i.test(lower)) {
    return { label: 'depressed', confidence: 0.82 }
  }
  if (/(happy|grateful|better|good|relaxed|calm|الحمد|مرتاح|labes|mlih|bekhir)/i.test(lower)) {
    return { label: 'happy', confidence: 0.7 }
  }
  if (/(panic|overwhelmed|stressed|can't breathe|anxious|قلق|متوتر|ضغط|barsha stress)/i.test(lower)) {
    return { label: 'anxious', confidence: 0.76 }
  }
  if (/(angry|crying|exhausted|drained|مش قادر|تعبان|fedayet|mnayek)/i.test(lower)) {
    return { label: 'distressed', confidence: 0.72 }
  }
  return { label: 'neutral', confidence: 0.62 }
}

export async function blobToSpeechAudioBase64(blob: Blob): Promise<string | undefined> {
  try {
    const dataUrl = await new Promise<string>((resolve, reject) => {
      const fr = new FileReader()
      fr.onloadend = () => resolve(String(fr.result ?? ''))
      fr.onerror = () => reject(new Error('read_failed'))
      fr.readAsDataURL(blob)
    })
    const raw = dataUrl.includes(',') ? dataUrl.split(',')[1] : dataUrl
    return raw || undefined
  } catch {
    return undefined
  }
}

export function pickVoiceRecorderMime(): string | undefined {
  if (typeof MediaRecorder === 'undefined') return undefined
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']
  for (const c of candidates) {
    if (MediaRecorder.isTypeSupported(c)) return c
  }
  return undefined
}

export function buildRecognitionDebugText(
  liveEmotion: LiveEmotion | null,
  lastRecognitionSentHints: RecognitionSentHints | null,
  latestResult: PsychologyMessageResult | null,
): string {
  const speechInFusion = !!latestResult?.fusion?.modalities_used?.includes('speech')

  const lines: string[] = []
  lines.push('━━ Face · live WS / periodic frame ━━')
  if (liveEmotion) {
    lines.push(`label: ${liveEmotion.label}`)
    lines.push(`confidence: ${pct01(liveEmotion.confidence)} (raw ${liveEmotion.confidence.toFixed(3)})`)
    lines.push(`distress_score: ${liveEmotion.distress_score?.toFixed(3) ?? '—'}`)
    lines.push(`timestamp: ${liveEmotion.timestamp}`)
  } else lines.push('(none — open camera preview or rely on WS + periodic frame inference)')
  lines.push('')
  lines.push('━━ Speech · last client/STT payload (voice + dictation) ━━')
  if (!lastRecognitionSentHints) lines.push('(no message sent yet in this session)')
  else {
    const h = lastRecognitionSentHints
    lines.push(
      `speech_transcript (STT excerpt): ${h.transcriptSnippet ?? '(not sent — typed-only turns omit transcript unless mic dictation added one)'}`,
    )
    if (h.speechAudioIncluded) {
      const ch = h.speechAudioBase64Chars
      const approxBytes = typeof ch === 'number' && ch > 0 ? Math.floor((ch * 3) / 4) : null
      lines.push(`speech_audio: yes${approxBytes != null ? ` (~${approxBytes} bytes from base64)` : ''}`)
    } else lines.push(`speech_audio: no (STT transcript only)`)
    lines.push(`emotion_hint from transcript heuristic: ${h.speech ? `${h.speech.label} · ${pct01(h.speech.confidence)}` : '(none — heuristic could not classify)'}`)
    lines.push(
      `(Voice mode sends transcript + speech_audio_base64 so the server can run audio emotion then fuse; typed chat sends text hints only unless you dictated text.)`,
    )
    lines.push('')
    lines.push('━━ Other modality hints bundled on same request ━━')
    lines.push(`face hint → ${h.face ? `${h.face.label} · conf ${pct01(h.face.confidence)}` : '— (no live face cached on payload)'}`)
    lines.push(
      `text (message body) heuristic → ${h.text ? `${h.text.label} · conf ${pct01(h.text.confidence)}` : '—'} (server still runs full text emotion model)`,
    )
  }
  lines.push('')
  lines.push('━━ Server fusion · last therapy response ━━')
  if (!latestResult?.fusion) lines.push('(no assistant reply yet — fusion appears after each exchange)')
  else {
    const f = latestResult.fusion
    lines.push(`fusion.label: ${f.label}`)
    lines.push(`fusion.confidence: ${pct01(f.confidence)} (raw ${f.confidence.toFixed(3)})`)
    lines.push(`distress_score: ${f.distress_score}`)
    lines.push(`stress_level: ${f.stress_level}`)
    lines.push(`sentiment_score (text-based on server): ${f.sentiment_score}`)
    lines.push(`modalities_used: ${f.modalities_used.join(', ')}`)
    lines.push(`speech listed in modalities_used: ${speechInFusion ? 'yes' : 'no'} (needs STT transcript and/or speech audio)`)
    lines.push(`response.emotion (top-level): ${latestResult.emotion}`)
  }
  return lines.join('\n')
}
