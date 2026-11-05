'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslations } from 'next-intl'
import { Noto_Sans_Arabic } from 'next/font/google'
import { useAuth } from '@/components/auth-context'
import { Button } from '@/components/ui/button'
import { consentRefusalMessage } from '@/lib/consent'
import { endPsychologySession, startPsychologySession } from '@/lib/psychology-api'
import type { AvatarPhase } from '@/components/psychology/sanadi-avatar'
import { SanadiMoodRing } from '@/components/psychology/sanadi-mood-ring'
import type { WaveformSpeaker } from '@/components/psychology/sanadi-waveform'
import { pct01, type ChatEntry } from '@/components/psychology/session-helpers'
import { CareTeamNotice, SessionIntro } from '@/components/psychology/session-intro'
import { LanguagePicker } from '@/components/psychology/session-pickers'
import { SessionChatView } from '@/components/psychology/session-chat-view'
import { SessionSettingsSheet } from '@/components/psychology/session-settings-sheet'
import { SessionVoiceView } from '@/components/psychology/session-voice-view'
import { useCameraEmotion } from '@/components/psychology/use-camera-emotion'
import { useDictation } from '@/components/psychology/use-dictation'
import { useReplySpeech } from '@/components/psychology/use-reply-speech'
import { useSessionPrefs } from '@/components/psychology/use-session-prefs'
import { useTherapyExchange } from '@/components/psychology/use-therapy-exchange'
import { useVoiceTurn } from '@/components/psychology/use-voice-turn'
import { avatarVoiceGender } from '@/lib/sanadi-avatars'
import { cn } from '@/lib/utils'

const notoSansArabic = Noto_Sans_Arabic({
  subsets: ['arabic'],
  weight: ['400', '500', '600'],
  display: 'swap',
})

export default function PsychologyPage() {
  const t = useTranslations('psychology')
  const { user } = useAuth()
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [sessionStarted, setSessionStarted] = useState(false)
  const [input, setInput] = useState('')
  const [cameraOptIn, setCameraOptIn] = useState(false)
  const [latestSpeechTranscript, setLatestSpeechTranscript] = useState('')
  const [startingSession, setStartingSession] = useState(false)
  const chatScrollRef = useRef<HTMLDivElement | null>(null)
  const [voiceModeActive, setVoiceModeActive] = useState(false)
  const [avatarPhase, setAvatarPhase] = useState<AvatarPhase>('idle')
  const [visitOrdinal, setVisitOrdinal] = useState(1)
  const [historyRefreshKey, setHistoryRefreshKey] = useState(0)
  const [recognitionDebugOpen, setRecognitionDebugOpen] = useState(false)
  const [sessionToolsOpen, setSessionToolsOpen] = useState(false)
  const [breathingCueDismissed, setBreathingCueDismissed] = useState(false)
  const lastAssistantReplySigRef = useRef<string>('')
  const blockedForReviewRef = useRef(false)
  const { preferredSessionLang, setPreferredSessionLang, sanadiAvatarPath, selectSanadiAvatar, speakReplies, setSpeakReplies } =
    useSessionPrefs()

  const role = user?.role
  const isPatient = role === 'patient'
  const voiceOk = !!user?.consent?.voice
  const voiceGender = avatarVoiceGender(sanadiAvatarPath)
  const {
    speaking,
    play: playReply,
    stop: stopReply,
    unlock: unlockReply,
    analyser: replyAnalyser,
  } = useReplySpeech({ enabled: speakReplies && voiceOk, voiceGender })
  // The voice id is in the cache key so a changed avatar never replays the old voice.
  const [lastSpokenId, setLastSpokenId] = useState<string | null>(null)
  const speakReply = useCallback(
    (messageId: string, text: string, language: string) => {
      setLastSpokenId(messageId)
      playReply(`${messageId}:${voiceGender}`, text, language)
    },
    [playReply, voiceGender],
  )
  // The voice turn's recorder callback keeps the render that started it; read the current speaker through a ref.
  const speakReplyRef = useRef(speakReply)
  useEffect(() => {
    speakReplyRef.current = speakReply
  }, [speakReply])

  useEffect(() => {
    if (!speakReplies || !voiceOk || !voiceModeActive) stopReply()
  }, [speakReplies, voiceOk, voiceModeActive, stopReply])

  const patientId = useMemo(() => {
    const fromSession = user?.userId
    if (typeof fromSession === 'number' && Number.isFinite(fromSession) && fromSession > 0) return fromSession
    const parsed = Number(user?.id || 0)
    return Number.isFinite(parsed) && parsed > 0 ? parsed : 0
  }, [user?.id, user?.userId])

  const ensureSessionStarted = useCallback(async (forceNew = false) => {
    if (!patientId) return null
    if (!forceNew && sessionId) return sessionId
    setStartingSession(true)
    blockedForReviewRef.current = false
    try {
      const payload = await startPsychologySession(patientId, preferredSessionLang)
      if (payload.allowed === false && payload.physician_review_required) blockedForReviewRef.current = true
      if (payload.allowed === false || !payload.session_id) return null
      setSessionId(payload.session_id)
      return payload.session_id
    } catch (err) {
      consentRefusalMessage(err) // a refusal opens the consent gate
      setSessionId(null)
      return null
    } finally {
      setStartingSession(false)
    }
  }, [patientId, sessionId, preferredSessionLang])

  const { cameraOn, liveEmotion, setLiveEmotion, videoRef, startCamera, stopCamera, captureFrameBase64 } =
    useCameraEmotion(patientId, isPatient)
  const {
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
  } = useTherapyExchange({
    patientId,
    ensureSessionStarted,
    cameraOn,
    captureFrameBase64,
    liveEmotion,
    setLiveEmotion,
    setAvatarPhase,
    setInput,
    setLatestSpeechTranscript,
    // Never auto-play a reply into an active recording (a second turn may start during transcription).
    speakReply: (messageId, text, language) => {
      if (!voiceRecordingRef.current) speakReplyRef.current(messageId, text, language)
    },
  })
  const { micListening, toggleMic, stopDictation } = useDictation(preferredSessionLang, setLatestSpeechTranscript, setInput)
  const {
    voiceRecording,
    voiceAvatarError,
    setVoiceAvatarError,
    voiceAnalyserRef,
    startVoiceRecordingTurn,
    stopVoiceRecordingTurn,
    releaseVoiceAudio,
  } = useVoiceTurn({
    patientId,
    voiceModeActive,
    sessionStarted,
    preferredSessionLang,
    latestLanguage: latestResult?.language_detected ?? null,
    setAvatarPhase,
    setChatError,
    sendTherapyExchange,
    unlockSpeech: unlockReply,
    stopSpeech: stopReply,
  })
  const voiceRecordingRef = useRef(voiceRecording)
  useEffect(() => {
    voiceRecordingRef.current = voiceRecording
  }, [voiceRecording])

  const displayEmotion = liveEmotion
    ? { label: liveEmotion.label, confidence: liveEmotion.confidence }
    : latestResult?.fusion
      ? { label: latestResult.fusion.label, confidence: latestResult.fusion.confidence }
      : latestResult
        ? { label: latestResult.emotion, confidence: 0.65 }
      : null
  const waveSpeaker: WaveformSpeaker = useMemo(() => {
    if (!voiceModeActive) return 'idle'
    if (voiceRecording) return 'patient'
    return 'idle'
  }, [voiceModeActive, voiceRecording])

  // Listening and thinking win over speaking; a new recording stops the speech anyway.
  const shownAvatarPhase: AvatarPhase = speaking && avatarPhase === 'idle' ? 'speaking' : avatarPhase

  const voicePhaseLine = useMemo(() => {
    if (shownAvatarPhase === 'listening') return t('voicePhaseListening')
    if (shownAvatarPhase === 'thinking') return t('voicePhaseThinking')
    if (shownAvatarPhase === 'speaking') return t('voicePhaseSpeaking')
    return t('voicePhaseIdle')
  }, [shownAvatarPhase, t])

  function listenTo(entry: ChatEntry) {
    unlockReply()
    speakReply(entry.id, entry.content, entry.language ?? 'en')
  }

  const showVoiceBreathingCue = useMemo(() => {
    if (!voiceModeActive || breathingCueDismissed) return false
    if (voiceRecording || avatarPhase === 'thinking') return false
    const lr = latestResult
    if (!lr) return false
    const d = lr.fusion?.distress_score ?? lr.distress_score
    if (typeof d === 'number' && Number.isFinite(d) && d >= 0.54) return true
    const lab = lr.fusion?.label ?? lr.emotion
    if (lab === 'anxious' || lab === 'distressed') return true
    return false
  }, [voiceModeActive, breathingCueDismissed, voiceRecording, avatarPhase, latestResult])

  useEffect(() => {
    const reply = latestResult?.reply?.trim() ?? ''
    if (!reply) return
    const sig = `${latestResult?.session_id ?? ''}|${reply.length}|${reply.slice(0, 160)}`
    if (sig !== lastAssistantReplySigRef.current) {
      lastAssistantReplySigRef.current = sig
      setBreathingCueDismissed(false)
    }
  }, [latestResult?.reply, latestResult?.session_id])

  const sessionDir = preferredSessionLang === 'ar' ? 'rtl' : 'ltr'
  const sessionLangAttr =
    preferredSessionLang === 'fr' ? 'fr' : preferredSessionLang === 'ar' ? 'ar' : preferredSessionLang === 'en' ? 'en' : 'en'

  useEffect(() => {
    chatScrollRef.current?.scrollTo({ top: chatScrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [chat])

  useEffect(() => {
    if (!liveEmotion) return
    console.log('[Sanadi] live face emotion (WS / frame)', {
      label: liveEmotion.label,
      confidence: liveEmotion.confidence,
      confidencePct: pct01(liveEmotion.confidence),
      distress_score: liveEmotion.distress_score,
      timestamp: liveEmotion.timestamp,
    })
  }, [liveEmotion])

  useEffect(() => {
    if (!latestResult) return
    const f = latestResult.fusion
    console.log('[Sanadi] last therapy fusion + modalities', {
      topLevelEmotion: latestResult.emotion,
      fusion: f
        ? {
            label: f.label,
            confidence: f.confidence,
            confidencePct: pct01(f.confidence),
            distress_score: f.distress_score,
            stress_level: f.stress_level,
            sentiment_score: f.sentiment_score,
            modalities_used: f.modalities_used,
            speechModalityIncluded: !!(f.modalities_used?.includes && f.modalities_used.includes('speech')),
          }
        : null,
    })
  }, [latestResult])

  async function submitMessage() {
    if (!input.trim() || voiceRecording) return
    await sendTherapyExchange({
      patientText: input.trim(),
      speechTranscript: latestSpeechTranscript || undefined,
      assistantUi: voiceModeActive ? 'voice' : 'stream',
      clearTypingDraft: true,
    })
  }

  async function closeSession() {
    const currentSessionId = sessionId
    const currentPatientId = patientId
    try {
      if (currentSessionId && currentPatientId) {
        await endPsychologySession(currentSessionId, currentPatientId)
      }
    } catch {
      // Non-blocking: local session should still close even if backend call fails.
      setChatError('Session closed locally. Remote sync will be retried on next session.')
    } finally {
      stopCamera()
      stopDictation()
      releaseVoiceAudio()
      stopReply()
      setVoiceModeActive(false)
      setAvatarPhase('idle')
      setSessionId(null)
      setSessionStarted(false)
      setChat([])
      setLatestResult(null)
      setLastRecognitionSentHints(null)
      setInput('')
      setLatestSpeechTranscript('')
      setHistoryRefreshKey((k) => k + 1)
    }
  }

  async function beginSession() {
    if (!isPatient || !patientId) return
    setChatError(null)
    const sid = await ensureSessionStarted(true)
    if (!sid) {
      setChatError(blockedForReviewRef.current ? t('reviewRequiredNotice') : 'Session could not start. Please try again.')
      return
    }
    try {
      const raw = typeof window !== 'undefined' ? window.sessionStorage.getItem('sanadi_session_visit_index') : null
      const parsed = raw ? Number.parseInt(raw, 10) : 0
      const next = Number.isFinite(parsed) && parsed >= 0 ? parsed + 1 : 1
      if (typeof window !== 'undefined') window.sessionStorage.setItem('sanadi_session_visit_index', String(next))
      setVisitOrdinal(next)
    } catch {
      setVisitOrdinal(1)
    }
    setSessionStarted(true)
    setChat([
      {
        id: 'welcome',
        role: 'assistant',
        content: t('welcomeMessage'),
        createdAt: new Date().toISOString(),
        kind: 'text',
      },
    ])
    if (cameraOptIn) await startCamera()
  }

  if (!isPatient) return <CareTeamNotice />

  if (!sessionStarted) {
    return (
      <div
        lang={sessionLangAttr}
        dir={sessionDir}
        className={cn(
          'relative min-h-[calc(100dvh-6rem)]',
          preferredSessionLang === 'ar' && notoSansArabic.className,
        )}
      >
        <div
          className="pointer-events-none absolute inset-x-0 top-0 h-48 bg-linear-to-b from-primary/[0.07] via-primary/2 to-transparent"
          aria-hidden
        />
        <SessionIntro
          preferredSessionLang={preferredSessionLang}
          onLanguageChange={setPreferredSessionLang}
          cameraOptIn={cameraOptIn}
          onCameraOptInChange={setCameraOptIn}
          startingSession={startingSession}
          onBegin={() => void beginSession()}
          chatError={chatError}
          patientId={patientId}
          historyRefreshKey={historyRefreshKey}
        />
      </div>
    )
  }

  const distressScore = latestResult?.fusion?.distress_score ?? latestResult?.distress_score
  const toggleCamera = () => (cameraOn ? stopCamera() : void startCamera())

  return (
    <div
      lang={sessionLangAttr}
      dir={sessionDir}
      className={cn(
        'fixed inset-0 z-50 flex h-[100dvh] min-h-0 flex-col bg-[color:var(--sanadi-shell-bg)] text-foreground',
        preferredSessionLang === 'ar' && notoSansArabic.className,
      )}
    >
      {(voiceRecording || micListening) && (
        <div
          className="pointer-events-none fixed left-3 top-[4.75rem] z-[120] flex items-center gap-2 rounded-full bg-black/50 px-2.5 py-1 text-[0.65rem] font-medium text-white md:left-4 md:top-20"
          role="status"
          aria-live="polite"
        >
          <span aria-hidden>●</span>
          <span>{t('recording')}</span>
          <span className="sr-only">{t('micActive')}</span>
        </div>
      )}

      <header className="relative z-[70] flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-x-2 gap-y-2 border-b border-border/40 bg-[color:var(--sanadi-shell-bg)]/95 px-3 py-2.5 backdrop-blur-md supports-[backdrop-filter]:bg-[color:var(--sanadi-shell-bg)]/85 md:px-4">
        <div className="flex min-w-0 max-w-[58vw] items-center gap-2 sm:max-w-none">
          <SanadiMoodRing
            emotion={displayEmotion?.label ?? null}
            distressScore={latestResult?.fusion?.distress_score ?? latestResult?.distress_score}
            confidence={displayEmotion?.confidence ?? null}
            className="h-9 w-9 shrink-0 rounded-full shadow-md ring-2 ring-border/35 md:h-10 md:w-10"
          />
          <span className="truncate text-sm font-semibold tracking-tight text-primary sm:text-base md:text-lg">Sanadi</span>
        </div>
        <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5 md:gap-2">
          <SessionSettingsSheet
            open={sessionToolsOpen}
            onOpenChange={setSessionToolsOpen}
            debugOpen={recognitionDebugOpen}
            onDebugOpenChange={setRecognitionDebugOpen}
            visitOrdinal={visitOrdinal}
            displayEmotion={displayEmotion}
            distressScore={distressScore}
            sanadiAvatarPath={sanadiAvatarPath}
            onSelectAvatar={selectSanadiAvatar}
            cameraOn={cameraOn}
            onStartCamera={() => void startCamera()}
            onStopCamera={stopCamera}
            speakReplies={speakReplies}
            onSpeakRepliesChange={setSpeakReplies}
            liveEmotion={liveEmotion}
            lastRecognitionSentHints={lastRecognitionSentHints}
            latestResult={latestResult}
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 rounded-full px-3 text-xs md:h-9"
            onClick={() => void closeSession()}
          >
            {t('endBtn')}
          </Button>
          <LanguagePicker value={preferredSessionLang} disabled onChange={() => {}} />
          <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-health-success/80" title="Live" aria-hidden />
        </div>
      </header>

      {cameraOn ? (
        <div
          className="pointer-events-auto fixed right-2 z-[60] w-20 max-w-[232px] overflow-hidden rounded-xl border border-border/90 bg-card shadow-2xl ring-1 ring-black/10 dark:ring-white/10 sm:right-3 sm:w-[min(40vw,200px)] sm:rounded-2xl md:right-5 md:w-[min(46vw,232px)]"
          style={{ top: 'max(4.5rem, calc(env(safe-area-inset-top, 0px) + 3.5rem))' }}
        >
          <div className="relative aspect-[4/3] bg-black">
            <video ref={videoRef} className="h-full w-full object-cover object-top" playsInline muted />
          </div>
        </div>
      ) : null}

      <div className="relative flex min-h-0 min-w-0 flex-1 flex-col bg-linear-to-b from-primary/[0.05] via-[color:var(--sanadi-shell-bg)] to-[color:var(--sanadi-shell-bg)]">
          {voiceModeActive ? (
            <SessionVoiceView
              cameraOn={cameraOn}
              onToggleCamera={toggleCamera}
              voiceAvatarError={voiceAvatarError}
              onAvatarError={setVoiceAvatarError}
              sanadiAvatarPath={sanadiAvatarPath}
              avatarPhase={shownAvatarPhase}
              emotion={displayEmotion?.label ?? null}
              distressScore={distressScore}
              voicePhaseLine={voicePhaseLine}
              showBreathingCue={showVoiceBreathingCue}
              onDismissBreathingCue={() => setBreathingCueDismissed(true)}
              analyserRef={voiceAnalyserRef}
              speechAnalyser={replyAnalyser}
              onStopSpeaking={stopReply}
              waveSpeaker={waveSpeaker}
              chatError={chatError}
              loading={loading}
              startingSession={startingSession}
              voiceRecording={voiceRecording}
              onSpeak={() => void startVoiceRecordingTurn()}
              onDoneSpeaking={stopVoiceRecordingTurn}
              onExitVoiceMode={() => setVoiceModeActive(false)}
            />
          ) : (
            <SessionChatView
              scrollRef={chatScrollRef}
              chat={chat}
              thoughtRecordByMessage={thoughtRecordByMessage}
              setThoughtRecordByMessage={setThoughtRecordByMessage}
              cameraOn={cameraOn}
              onToggleCamera={toggleCamera}
              micListening={micListening}
              onToggleMic={toggleMic}
              input={input}
              onInputChange={setInput}
              onSubmit={() => void submitMessage()}
              onVoiceMode={() => setVoiceModeActive(true)}
              loading={loading}
              startingSession={startingSession}
              voiceRecording={voiceRecording}
              chatError={chatError}
              onListen={speakReplies ? listenTo : undefined}
              speakingMessageId={speaking ? lastSpokenId : null}
              onStopSpeaking={stopReply}
            />
          )}
      </div>
    </div>
  )
}
