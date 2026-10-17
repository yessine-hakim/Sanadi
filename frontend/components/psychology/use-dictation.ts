'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { transcribePsychologyVoice } from '@/lib/psychology-api'
import { pickVoiceRecorderMime, type PreferredSessionLang } from './session-helpers'

/** Typed-chat mic: records a clip, transcribes it, and appends the text to the draft. */
export function useDictation(
  preferredSessionLang: PreferredSessionLang,
  setLatestSpeechTranscript: (text: string) => void,
  setInput: (update: (prev: string) => string) => void,
) {
  const [micListening, setMicListening] = useState(false)
  const dictationRecorderRef = useRef<MediaRecorder | null>(null)

  const toggleMic = useCallback(() => {
    if (micListening) {
      dictationRecorderRef.current?.stop()
      return
    }
    void (async () => {
      if (!navigator.mediaDevices?.getUserMedia) return
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true },
        })
        const mime = pickVoiceRecorderMime()
        const chunks: BlobPart[] = []
        const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream)
        dictationRecorderRef.current = recorder
        recorder.ondataavailable = (e) => { if (e.data.size > 0) chunks.push(e.data) }
        recorder.onstop = () => {
          stream.getTracks().forEach((t) => t.stop())
          dictationRecorderRef.current = null
          setMicListening(false)
          const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' })
          if (blob.size < 400) return
          void (async () => {
            try {
              const fd = new FormData()
              const ext = blob.type.includes('mp4') ? 'mp4' : 'webm'
              fd.append('audio', blob, `dictation.${ext}`)
              const lang = preferredSessionLang !== 'mixed' ? preferredSessionLang : null
              if (lang) fd.append('language_hint', lang)
              const tr = await transcribePsychologyVoice(fd)
              const text = tr.text.trim()
              if (text) {
                setLatestSpeechTranscript(text)
                setInput((prev) => (prev ? `${prev} ${text}` : text))
              }
            } catch {
              /* transcription failed — user can type manually */
            }
          })()
        }
        recorder.start(240)
        setMicListening(true)
      } catch {
        /* microphone permission denied */
      }
    })()
  }, [micListening, preferredSessionLang])

  const stopDictation = useCallback(() => {
    dictationRecorderRef.current?.stop()
  }, [])

  useEffect(() => {
    return () => {
      dictationRecorderRef.current?.stop()
    }
  }, [])

  return { micListening, toggleMic, stopDictation }
}
