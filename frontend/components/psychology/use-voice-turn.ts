'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { transcribePsychologyVoice, type PsychologyMessageResult } from '@/lib/psychology-api'
import type { AvatarPhase } from './sanadi-avatar'
import { blobToSpeechAudioBase64, pickVoiceRecorderMime, type PreferredSessionLang } from './session-helpers'
import type { SendTherapyExchangeArgs } from './use-therapy-exchange'

type VoiceTurnDeps = {
  patientId: number
  voiceModeActive: boolean
  sessionStarted: boolean
  preferredSessionLang: PreferredSessionLang
  latestLanguage: PsychologyMessageResult['language_detected'] | null
  setAvatarPhase: (phase: AvatarPhase) => void
  setChatError: (message: string | null) => void
  sendTherapyExchange: (args: SendTherapyExchangeArgs) => Promise<void>
  unlockSpeech: () => void
  stopSpeech: () => void
}

/** Voice mode: record one spoken turn, transcribe it, and send it with the audio for speech emotion. */
export function useVoiceTurn({
  patientId,
  voiceModeActive,
  sessionStarted,
  preferredSessionLang,
  latestLanguage,
  setAvatarPhase,
  setChatError,
  sendTherapyExchange,
  unlockSpeech,
  stopSpeech,
}: VoiceTurnDeps) {
  const [voiceRecording, setVoiceRecording] = useState(false)
  const [voiceAvatarError, setVoiceAvatarError] = useState<string | null>(null)
  const voiceRecorderRef = useRef<MediaRecorder | null>(null)
  const discardVoiceRecordingRef = useRef(false)
  const voiceStreamRef = useRef<MediaStream | null>(null)
  const latestResultLangRef = useRef<PsychologyMessageResult['language_detected'] | null>(null)
  const voiceAnalyserRef = useRef<AnalyserNode | null>(null)
  const recordingAudioCtxRef = useRef<AudioContext | null>(null)

  useEffect(() => {
    return () => {
      voiceRecorderRef.current?.stop()
      voiceStreamRef.current?.getTracks().forEach((t) => t.stop())
    }
  }, [])

  useEffect(() => {
    latestResultLangRef.current = latestLanguage ?? null
  }, [latestLanguage])

  useEffect(() => {
    if (!voiceModeActive) {
      discardVoiceRecordingRef.current = true
      if (voiceRecorderRef.current && voiceRecorderRef.current.state !== 'inactive') {
        voiceRecorderRef.current.stop()
      }
      voiceStreamRef.current?.getTracks().forEach((t) => t.stop())
      voiceStreamRef.current = null
      setVoiceRecording(false)
      setAvatarPhase('idle')
      setVoiceAvatarError(null)
    }
  }, [voiceModeActive])

  const startVoiceRecordingTurn = useCallback(async () => {
    discardVoiceRecordingRef.current = false
    if (!patientId || !voiceModeActive) return
    if (!navigator.mediaDevices?.getUserMedia) {
      setChatError('Microphone is not available in this browser.')
      return
    }
    const existing = voiceRecorderRef.current
    if (existing && existing.state !== 'inactive') return
    // Still inside the Speak tap (before any await): unlocking here lets this turn's reply play aloud.
    unlockSpeech()
    stopSpeech()
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      })
      voiceStreamRef.current = stream
      void recordingAudioCtxRef.current?.close()
      recordingAudioCtxRef.current = null
      voiceAnalyserRef.current = null
      try {
        const AC =
          typeof window !== 'undefined'
            ? window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
            : null
        if (AC) {
          const ctx = new AC()
          await ctx.resume().catch(() => {})
          recordingAudioCtxRef.current = ctx
          const analyser = ctx.createAnalyser()
          analyser.fftSize = 256
          const src = ctx.createMediaStreamSource(stream)
          src.connect(analyser)
          voiceAnalyserRef.current = analyser
        }
      } catch {
        /* optional waveform */
      }
      const mime = pickVoiceRecorderMime()
      const chunks: BlobPart[] = []
      const recorder =
        mime && typeof MediaRecorder !== 'undefined' ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream)
      voiceRecorderRef.current = recorder
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunks.push(event.data)
      }
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        void recordingAudioCtxRef.current?.close()
        recordingAudioCtxRef.current = null
        voiceAnalyserRef.current = null
        voiceStreamRef.current = null
        voiceRecorderRef.current = null
        const aborted = discardVoiceRecordingRef.current
        discardVoiceRecordingRef.current = false
        void (async () => {
          if (aborted) {
            setVoiceRecording(false)
            setAvatarPhase('idle')
            return
          }
          const blob = new Blob(chunks, { type: recorder.mimeType || mime || 'audio/webm' })
          setVoiceRecording(false)
          if (blob.size < 400) {
            setAvatarPhase('idle')
            setChatError('That clip was too short. Tap Speak again.')
            return
          }
          setAvatarPhase('thinking')
          try {
            const fd = new FormData()
            const typ = blob.type || ''
            const ext = typ.includes('mp4') || typ.includes('m4a') ? 'mp4' : typ.includes('webm') ? 'webm' : 'webm'
            fd.append('audio', blob, `recording.${ext}`)
            const hintLang = latestResultLangRef.current
            const explicitPref = preferredSessionLang !== 'mixed' ? preferredSessionLang : null
            const fromTurn = hintLang && hintLang !== 'mixed' ? (hintLang === 'darija' ? 'darija' : hintLang) : null
            const sttHint = explicitPref || fromTurn
            if (sttHint) {
              fd.append('language_hint', sttHint === 'darija' ? 'darija' : sttHint)
            }
            const tr = await transcribePsychologyVoice(fd)
            const trimmed = tr.text.trim()
            if (!trimmed) {
              setAvatarPhase('idle')
              setChatError('No speech detected — try speaking a little longer.')
              return
            }
            const b64 = await blobToSpeechAudioBase64(blob)
            await sendTherapyExchange({
              patientText: trimmed,
              speechTranscript: trimmed,
              speechAudioBase64: b64,
              assistantUi: 'voice',
              clearTypingDraft: false,
            })
          } catch {
            setChatError('Voice transcription failed (check STT/API). Retry or turn off Voice mode.')
            setAvatarPhase('idle')
          }
        })()
      }
      recorder.start(240)
      setVoiceRecording(true)
      setAvatarPhase('listening')
    } catch {
      setChatError('Microphone permission is required for Voice mode.')
      setAvatarPhase('idle')
    }
  }, [patientId, preferredSessionLang, voiceModeActive, unlockSpeech, stopSpeech])

  const stopVoiceRecordingTurn = useCallback(() => {
    const rec = voiceRecorderRef.current
    if (!rec || rec.state === 'inactive') return
    rec.stop()
  }, [])

  const abandonVoiceRecordingTurn = useCallback(() => {
    discardVoiceRecordingRef.current = true
    const rec = voiceRecorderRef.current
    if (rec && rec.state !== 'inactive') {
      rec.stop()
    }
  }, [])

  useEffect(() => {
    if (!sessionStarted) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && voiceRecording) {
        abandonVoiceRecordingTurn()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [sessionStarted, voiceRecording, abandonVoiceRecordingTurn])

  /** Session close: drop the waveform audio graph and mark the recorder idle. */
  const releaseVoiceAudio = useCallback(() => {
    void recordingAudioCtxRef.current?.close()
    recordingAudioCtxRef.current = null
    voiceAnalyserRef.current = null
    setVoiceRecording(false)
  }, [])

  return {
    voiceRecording,
    voiceAvatarError,
    setVoiceAvatarError,
    voiceAnalyserRef,
    startVoiceRecordingTurn,
    stopVoiceRecordingTurn,
    releaseVoiceAudio,
  }
}
