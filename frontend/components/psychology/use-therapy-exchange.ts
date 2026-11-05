'use client'

import { useState, type Dispatch, type SetStateAction } from 'react'
import { useTranslations } from 'next-intl'
import { consentRefusalMessage } from '@/lib/consent'
import { sendPsychologyMessage, type PsychologyMessageResult } from '@/lib/psychology-api'
import type { AvatarPhase } from './sanadi-avatar'
import {
  clipSnippet,
  inferSpeechEmotionFromText,
  type ChatEntry,
  type LiveEmotion,
  type RecognitionSentHints,
  type ThoughtRecord,
} from './session-helpers'

type ExchangeDeps = {
  patientId: number
  ensureSessionStarted: (forceNew?: boolean) => Promise<string | null>
  cameraOn: boolean
  captureFrameBase64: () => string | null
  liveEmotion: LiveEmotion | null
  setLiveEmotion: Dispatch<SetStateAction<LiveEmotion | null>>
  setAvatarPhase: (phase: AvatarPhase) => void
  setInput: (value: string) => void
  setLatestSpeechTranscript: (value: string) => void
  /** Voice mode only: speak a reply once it is on screen. */
  speakReply?: (messageId: string, text: string, language: string) => void
}

export type SendTherapyExchangeArgs = {
  patientText: string
  speechTranscript?: string
  speechAudioBase64?: string
  assistantUi: 'stream' | 'voice'
  clearTypingDraft?: boolean
}

/** Chat transcript and one therapy turn: send the multimodal message, then show (or stream) the reply. */
export function useTherapyExchange(deps: ExchangeDeps) {
  const { patientId, ensureSessionStarted, cameraOn, captureFrameBase64, liveEmotion, setLiveEmotion, setAvatarPhase } = deps
  const tc = useTranslations('common')
  const [chat, setChat] = useState<ChatEntry[]>([])
  const [latestResult, setLatestResult] = useState<PsychologyMessageResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [chatError, setChatError] = useState<string | null>(null)
  const [thoughtRecordByMessage, setThoughtRecordByMessage] = useState<Record<string, ThoughtRecord>>({})
  const [lastRecognitionSentHints, setLastRecognitionSentHints] = useState<RecognitionSentHints | null>(null)

  async function streamAssistantMessage(content: string, language: string, techniqueUsed?: string) {
    const id = `${Date.now()}-assistant`
    setChat((old) => [...old, { id, role: 'assistant', content: '', createdAt: new Date().toISOString(), kind: 'text', language }])
    for (let i = 1; i <= content.length; i += 2) {
      const partial = content.slice(0, i)
      setChat((old) => old.map((m) => (m.id === id ? { ...m, content: partial } : m)))
      await new Promise((resolve) => window.setTimeout(resolve, 12))
    }
    if (techniqueUsed === 'cognitive_restructuring') {
      const thoughtId = `${Date.now()}-thought-record`
      setThoughtRecordByMessage((old) => ({
        ...old,
        [thoughtId]: { event: '', thought: '', feeling: '', reframe: '' },
      }))
      setChat((old) => [
        ...old,
        {
          id: thoughtId,
          role: 'assistant',
          content: '',
          createdAt: new Date().toISOString(),
          kind: 'thought_record',
        },
      ])
    }
  }

  async function appendAssistantAssistantContent(result: PsychologyMessageResult, assistantBehavior: 'stream' | 'voice') {
    if (assistantBehavior === 'voice') {
      const id = `${Date.now()}-assistant`
      setChat((old) => [
        ...old,
        {
          id,
          role: 'assistant',
          content: result.reply,
          createdAt: new Date().toISOString(),
          kind: 'text',
          language: result.language_detected,
        },
      ])
      deps.speakReply?.(id, result.reply, result.language_detected)
      if (result.technique_used === 'cognitive_restructuring') {
        const thoughtId = `${Date.now()}-thought-record`
        setThoughtRecordByMessage((old) => ({
          ...old,
          [thoughtId]: { event: '', thought: '', feeling: '', reframe: '' },
        }))
        setChat((old) => [
          ...old,
          {
            id: thoughtId,
            role: 'assistant',
            content: '',
            createdAt: new Date().toISOString(),
            kind: 'thought_record',
          },
        ])
      }
      // Release the 'thinking' phase set when the turn started; the page shows 'speaking' while audio plays.
      setAvatarPhase('idle')
      return
    }
    await streamAssistantMessage(result.reply, result.language_detected, result.technique_used)
  }

  async function sendTherapyExchange(args: SendTherapyExchangeArgs) {
    const patientText = args.patientText.trim()
    if (!patientText) return
    if (!patientId) {
      setChatError('Your patient profile is not loaded yet. Refresh the page and try again.')
      if (args.assistantUi === 'voice') setAvatarPhase('idle') // the voice path set 'thinking' before calling us
      return
    }
    setChatError(null)
    const activeSessionId = await ensureSessionStarted()
    if (!activeSessionId) {
      setChatError('Could not start a therapy session. Please try again in a moment.')
      if (args.assistantUi === 'voice') setAvatarPhase('idle')
      return
    }
    const transcript = (args.speechTranscript ?? '').trim()
    const speechSource = transcript || patientText
    const speechEmotion = inferSpeechEmotionFromText(speechSource)
    const liveFrame = cameraOn ? captureFrameBase64() : null
    const multimodalPayload = {
      session_id: activeSessionId,
      patient_id: patientId,
      text: patientText,
      face_frame_base64: liveFrame || undefined,
      face_emotion: liveEmotion?.label,
      face_confidence: liveEmotion?.confidence,
      speech_transcript: transcript || undefined,
      speech_emotion: speechEmotion?.label,
      speech_confidence: speechEmotion?.confidence,
      ...(args.speechAudioBase64 ? { speech_audio_base64: args.speechAudioBase64 } : {}),
    }
    const textHeuristicEmotion = inferSpeechEmotionFromText(patientText)
    setLastRecognitionSentHints({
      face:
        typeof liveEmotion?.label === 'string' && typeof liveEmotion.confidence === 'number'
          ? { label: liveEmotion.label, confidence: liveEmotion.confidence }
          : null,
      speech:
        speechEmotion && typeof speechEmotion.confidence === 'number'
          ? { label: speechEmotion.label, confidence: speechEmotion.confidence }
          : null,
      text:
        textHeuristicEmotion && typeof textHeuristicEmotion.confidence === 'number'
          ? { label: textHeuristicEmotion.label, confidence: textHeuristicEmotion.confidence }
          : null,
      transcriptSnippet: clipSnippet(transcript),
      speechAudioIncluded: Boolean(args.speechAudioBase64),
      speechAudioBase64Chars: args.speechAudioBase64?.length ?? null,
    })
    if (args.clearTypingDraft) {
      deps.setInput('')
      deps.setLatestSpeechTranscript('')
    }
    if (args.assistantUi === 'voice') {
      setAvatarPhase('thinking')
    }
    setChat((old) => [...old, { id: `${Date.now()}-patient`, role: 'patient', content: patientText, createdAt: new Date().toISOString(), kind: 'text' }])
    setLoading(true)
    try {
      let result: PsychologyMessageResult
      try {
        result = await sendPsychologyMessage(multimodalPayload)
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error)
        const likelySessionIssue = /session|404|403|not found|invalid/i.test(message)
        if (!likelySessionIssue) throw error
        const refreshedSessionId = await ensureSessionStarted(true)
        if (!refreshedSessionId) throw error
        result = await sendPsychologyMessage({ ...multimodalPayload, session_id: refreshedSessionId })
      }
      setLatestResult(result)
      setLiveEmotion((prev) => ({
        label: result.fusion?.label ?? result.emotion,
        confidence: result.fusion?.confidence ?? prev?.confidence ?? 0.65,
        distress_score: result.fusion?.distress_score ?? result.distress_score,
        timestamp: new Date().toISOString(),
      }))
      await appendAssistantAssistantContent(result, args.assistantUi === 'voice' ? 'voice' : 'stream')
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      const refusal = consentRefusalMessage(error, 'patient') // therapy is patient-only
      setChatError(
        refusal
          ? tc(refusal)
          : args.assistantUi === 'voice'
            ? 'Voice reply was not delivered. Retry or disable Voice mode.'
            : 'Message was not sent. Please try again.',
      )
      if (args.assistantUi === 'voice') setAvatarPhase('idle')
      setChat((old) => [
        ...old,
        {
          id: `${Date.now()}-assistant-error`,
          role: 'assistant',
          content: `I could not process that right now (${message.slice(0, 120)}). Please retry.`,
          createdAt: new Date().toISOString(),
          kind: 'error',
        },
      ])
    } finally {
      setLoading(false)
    }
  }

  return {
    chat,
    setChat,
    latestResult,
    setLatestResult,
    loading,
    chatError,
    setChatError,
    thoughtRecordByMessage,
    setThoughtRecordByMessage,
    lastRecognitionSentHints,
    setLastRecognitionSentHints,
    sendTherapyExchange,
  }
}
