'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { consentRefusalMessage } from '@/lib/consent'
import { detectEmotionFrame, psychologyWsBase } from '@/lib/psychology-api'
import type { LiveEmotion } from './session-helpers'

/** Camera preview plus live face emotion: a WebSocket stream with periodic HTTP frame inference as fallback. */
export function useCameraEmotion(patientId: number, isPatient: boolean) {
  const [cameraOn, setCameraOn] = useState(false)
  const [liveEmotion, setLiveEmotion] = useState<LiveEmotion | null>(null)
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const wsRef = useRef<WebSocket | null>(null)
  const captureTimerRef = useRef<number | null>(null)
  const wsReconnectTimerRef = useRef<number | null>(null)
  const keepCameraAliveRef = useRef(false)
  const captureCanvasRef = useRef<HTMLCanvasElement | null>(null)
  const lastEmotionUpdateMsRef = useRef<number>(0)

  const stopCamera = useCallback(() => {
    keepCameraAliveRef.current = false
    if (captureTimerRef.current != null) {
      window.clearInterval(captureTimerRef.current)
      captureTimerRef.current = null
    }
    if (wsReconnectTimerRef.current != null) {
      window.clearTimeout(wsReconnectTimerRef.current)
      wsReconnectTimerRef.current = null
    }
    wsRef.current?.close()
    wsRef.current = null
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
    setCameraOn(false)
    setLiveEmotion(null)
  }, [])

  const captureFrameAndInferEmotion = useCallback(
    async (canvas: HTMLCanvasElement, width: number, height: number) => {
      const vid = videoRef.current
      if (!vid || !patientId) return
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      ctx.drawImage(vid, 0, 0, width, height)
      const frame = canvas.toDataURL('image/jpeg', 0.55)

      const socket = wsRef.current
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ frame_base64: frame }))
        const staleMs = Date.now() - lastEmotionUpdateMsRef.current
        if (staleMs < 1600) return
      }
      try {
        const inferred = await detectEmotionFrame(patientId, frame)
        setLiveEmotion({
          label: inferred.label,
          confidence: inferred.confidence,
          distress_score: inferred.distress_score,
          timestamp: inferred.timestamp,
        })
        lastEmotionUpdateMsRef.current = Date.now()
      } catch (err) {
        // A consent refusal stops the camera (the helper opens the gate); other errors are intermittent.
        if (consentRefusalMessage(err)) stopCamera()
      }
    },
    [patientId, stopCamera],
  )

  const captureFrameBase64 = useCallback((): string | null => {
    const vid = videoRef.current
    if (!vid) return null
    if (!captureCanvasRef.current) captureCanvasRef.current = document.createElement('canvas')
    const canvas = captureCanvasRef.current
    const width = 320
    const height = 240
    canvas.width = width
    canvas.height = height
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    ctx.drawImage(vid, 0, 0, width, height)
    return canvas.toDataURL('image/jpeg', 0.6)
  }, [])

  const startCamera = useCallback(async () => {
    if (!patientId || !isPatient) return
    try {
      keepCameraAliveRef.current = true
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false })
      streamRef.current = stream
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        await videoRef.current.play().catch(() => {})
      }
      const wsUrl = `${psychologyWsBase()}${process.env.NEXT_PUBLIC_PSYCHOLOGY_PREFIX || '/psychology'}/ws/emotion/${patientId}`
      let failedOpens = 0
      const connectWs = () => {
        if (!keepCameraAliveRef.current) return
        const ws = new WebSocket(wsUrl)
        wsRef.current = ws
        let opened = false
        ws.onopen = () => {
          opened = true
          failedOpens = 0
        }
        ws.onclose = (ev) => {
          wsRef.current = null
          if (!keepCameraAliveRef.current) return
          // 4403: consent withdrawn. A refusal before accept reaches the browser as 1006, so also stop after 3 failed opens.
          if (ev.code === 4403 || (!opened && ++failedOpens >= 3)) return
          if (wsReconnectTimerRef.current != null) window.clearTimeout(wsReconnectTimerRef.current)
          wsReconnectTimerRef.current = window.setTimeout(connectWs, 1200)
        }
        ws.onmessage = (ev) => {
          try {
            const data = JSON.parse(String(ev.data)) as LiveEmotion
            setLiveEmotion(data)
            lastEmotionUpdateMsRef.current = Date.now()
          } catch {
            /* ignore */
          }
        }
      }
      connectWs()
      const canvas = document.createElement('canvas')
      const w = 320
      const h = 240
      canvas.width = w
      canvas.height = h
      const tick = () => {
        void captureFrameAndInferEmotion(canvas, w, h)
      }
      captureTimerRef.current = window.setInterval(tick, 450)
      lastEmotionUpdateMsRef.current = 0
      setCameraOn(true)
    } catch {
      keepCameraAliveRef.current = false
      setCameraOn(false)
    }
  }, [captureFrameAndInferEmotion, isPatient, patientId])

  useEffect(() => () => stopCamera(), [stopCamera])

  /** Bind MediaStream after floating `<video>` mounts (ref was null during `startCamera`). */
  useEffect(() => {
    if (!cameraOn) return
    const stream = streamRef.current
    const el = videoRef.current
    if (!stream || !el) return
    if (el.srcObject !== stream) {
      el.srcObject = stream
      void el.play().catch(() => {})
    }
  }, [cameraOn])

  return { cameraOn, liveEmotion, setLiveEmotion, videoRef, startCamera, stopCamera, captureFrameBase64 }
}
