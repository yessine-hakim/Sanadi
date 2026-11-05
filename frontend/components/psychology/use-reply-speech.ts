'use client'

import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import { speakPsychologyReply } from '@/lib/psychology-api'
import { ReplySpeechPlayer } from '@/lib/reply-speech-player'

type Audio = { ctx: AudioContext; analyser: AnalyserNode }

function makePlayer(audio: RefObject<Audio | null>, onSpeakingChange: (speaking: boolean) => void) {
  return new ReplySpeechPlayer({
    // play() always passes a fetcher bound to the message's language and voice.
    fetchChunk: () => Promise.reject(new Error('no speech fetcher')),
    playBlob: async (blob, signal) => {
      const a = audio.current
      if (!a || signal.aborted) return
      // A suspended or interrupted context (iOS) never ends the source; stop quietly instead of hanging.
      if (a.ctx.state !== 'running') throw new Error('audio context not running')
      const buffer = await a.ctx.decodeAudioData(await blob.arrayBuffer())
      if (signal.aborted) return
      const source = a.ctx.createBufferSource()
      source.buffer = buffer
      source.connect(a.analyser)
      await new Promise<void>((resolve) => {
        const abort = () => source.stop()
        source.onended = () => {
          signal.removeEventListener('abort', abort)
          source.disconnect()
          resolve()
        }
        signal.addEventListener('abort', abort, { once: true })
        source.start()
      })
    },
    onSpeakingChange,
  })
}

/** Speaks psychology replies through one AudioContext; the analyser drives the avatar's mouth. */
export function useReplySpeech({ enabled, voiceGender }: { enabled: boolean; voiceGender: 'female' | 'male' }) {
  const [speaking, setSpeaking] = useState(false)
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null)
  const audioRef = useRef<Audio | null>(null)
  const playerRef = useRef<ReplySpeechPlayer | null>(null)

  /** Call from a tap handler: browsers only allow audio started inside a user gesture. */
  const unlock = useCallback(() => {
    if (!audioRef.current) {
      if (typeof AudioContext === 'undefined') return
      const ctx = new AudioContext()
      const node = ctx.createAnalyser()
      node.connect(ctx.destination)
      audioRef.current = { ctx, analyser: node }
      setAnalyser(node)
    }
    audioRef.current.ctx.resume().catch(() => {})
  }, [])

  const play = useCallback(
    (messageId: string, text: string, language: string) => {
      if (!enabled || !audioRef.current) return
      playerRef.current ??= makePlayer(audioRef, setSpeaking)
      void playerRef.current.play(messageId, text, (t) => speakPsychologyReply(t, language, voiceGender))
    },
    [enabled, voiceGender],
  )

  const stop = useCallback(() => playerRef.current?.stop(), [])

  useEffect(
    () => () => {
      playerRef.current?.stop()
      audioRef.current?.ctx.close().catch(() => {})
      audioRef.current = null
    },
    [],
  )

  return { speaking, play, stop, unlock, analyser }
}
