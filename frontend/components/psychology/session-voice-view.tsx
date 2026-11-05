'use client'

import { Suspense, lazy, type RefObject } from 'react'
import { useTranslations } from 'next-intl'
import { CameraOff, Keyboard, Square, Video } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { AiDisclaimer } from '@/components/ai-disclaimer'
import { useAuth } from '@/components/auth-context'
import type { AvatarPhase } from '@/components/psychology/sanadi-avatar'
import { SanadiBreathingCue } from '@/components/psychology/sanadi-breathing-cue'
import { SanadiVoiceWaveform, type WaveformSpeaker } from '@/components/psychology/sanadi-waveform'
import { cn } from '@/lib/utils'
import { VoiceAvatarErrorBoundary } from './session-pickers'
import type { LiveEmotion } from './session-helpers'

const SanadiTalkingHead = lazy(() =>
  import('@/components/psychology/sanadi-r3f-avatar').then((m) => ({ default: m.SanadiTalkingHead })),
)

/** Voice mode: the talking avatar, phase line, breathing cue, waveform, and the speak controls. */
export function SessionVoiceView({
  cameraOn,
  onToggleCamera,
  voiceAvatarError,
  onAvatarError,
  sanadiAvatarPath,
  avatarPhase,
  emotion,
  distressScore,
  voicePhaseLine,
  showBreathingCue,
  onDismissBreathingCue,
  analyserRef,
  speechAnalyser,
  onStopSpeaking,
  waveSpeaker,
  chatError,
  loading,
  startingSession,
  voiceRecording,
  onSpeak,
  onDoneSpeaking,
  onExitVoiceMode,
}: {
  cameraOn: boolean
  onToggleCamera: () => void
  voiceAvatarError: string | null
  onAvatarError: (message: string) => void
  sanadiAvatarPath: string
  avatarPhase: AvatarPhase
  emotion: LiveEmotion['label'] | null
  distressScore: number | undefined
  voicePhaseLine: string
  showBreathingCue: boolean
  onDismissBreathingCue: () => void
  analyserRef: RefObject<AnalyserNode | null>
  speechAnalyser: AnalyserNode | null
  onStopSpeaking: () => void
  waveSpeaker: WaveformSpeaker
  chatError: string | null
  loading: boolean
  startingSession: boolean
  voiceRecording: boolean
  onSpeak: () => void
  onDoneSpeaking: () => void
  onExitVoiceMode: () => void
}) {
  const t = useTranslations('psychology')
  const { user } = useAuth()
  const cameraOk = !!user?.consent?.camera
  const voiceOk = !!user?.consent?.voice
  return (
    <>
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className={cn('relative z-0 min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-3', cameraOn && 'pt-20 sm:pt-3')}>
          <div className="mx-auto flex min-h-full w-full max-w-lg flex-col items-center justify-center gap-4 pb-6">
            <div className="flex min-h-[min(44svh,400px)] max-h-[52svh] w-full max-w-[min(92vw,28rem)] flex-1 flex-col items-center justify-end">
              {voiceAvatarError ? (
                <div className="flex size-full min-h-[min(40svh,320px)] items-center justify-center px-6 text-center text-sm text-muted-foreground">
                  Companion avatar could not load. You can keep talking — voice mode still works without it.
                </div>
              ) : (
                <VoiceAvatarErrorBoundary onError={onAvatarError}>
                  <Suspense
                    fallback={
                      <div className="flex size-full min-h-[min(40svh,320px)] items-center justify-center text-sm text-muted-foreground">
                        {t('loadingAvatar')}
                      </div>
                    }
                  >
                    <SanadiTalkingHead
                      active
                      variant="voiceHero"
                      glbUrl={sanadiAvatarPath}
                      phase={avatarPhase}
                      emotion={emotion}
                      distressScore={distressScore}
                      analyser={speechAnalyser}
                    />
                  </Suspense>
                </VoiceAvatarErrorBoundary>
              )}
            </div>
            <p className="text-balance text-center text-sm font-medium text-muted-foreground">{voicePhaseLine}</p>
            {avatarPhase === 'speaking' ? (
              <Button type="button" variant="outline" size="sm" className="rounded-full px-4" onClick={onStopSpeaking}>
                <Square className="h-3.5 w-3.5" aria-hidden />
                {t('stopSpeaking')}
              </Button>
            ) : null}

            {showBreathingCue ? (
              <SanadiBreathingCue className="w-full max-w-[480px]" onDismiss={onDismissBreathingCue} />
            ) : null}

            <div className="w-full max-w-[480px] shrink-0 overflow-hidden rounded-2xl border border-border/70 bg-card/95 p-4 shadow-sm">
              <p className="mb-3 text-center text-xs font-medium tracking-wide text-muted-foreground">{t('yourVoice')}</p>
              <SanadiVoiceWaveform
                analyserRef={analyserRef}
                speaker={waveSpeaker}
                height={72}
                className="opacity-95"
              />
            </div>
          </div>
        </div>
      </div>

      <div className="relative z-20 shrink-0 border-t border-border/40 bg-[color:var(--sanadi-shell-bg)] px-3 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-[0_-12px_24px_-18px_rgb(15_23_42/0.12)] dark:shadow-[0_-12px_24px_-18px_rgb(0_0_0/0.45)]">
        {chatError ? (
          <p className="mx-auto mb-3 max-w-lg text-center text-xs text-destructive">{chatError}</p>
        ) : null}
        {!(cameraOk && voiceOk) && (
          <p className="mx-auto mb-3 max-w-lg text-center text-xs text-muted-foreground">{t('enableInSettings')}</p>
        )}
        <div className="mx-auto flex w-full max-w-lg items-stretch gap-2">
          <span title={cameraOk ? undefined : t('enableInSettings')}>
            <Button
              type="button"
              size="icon"
              variant={cameraOn ? 'secondary' : 'outline'}
              className="h-12 w-12 shrink-0 rounded-2xl"
              aria-label={cameraOn ? 'Turn camera off' : 'Turn camera on'}
              aria-pressed={cameraOn}
              disabled={!cameraOk}
              onClick={onToggleCamera}
            >
              {cameraOn ? <CameraOff className="h-5 w-5" aria-hidden /> : <Video className="h-5 w-5" aria-hidden />}
            </Button>
          </span>
          <span className="flex flex-1" title={voiceOk ? undefined : t('enableInSettings')}>
            <Button
              type="button"
              className="min-h-12 flex-1 rounded-2xl px-4 text-sm font-semibold sm:text-base"
              disabled={loading || startingSession || !voiceOk}
              onClick={() => (voiceRecording ? onDoneSpeaking() : onSpeak())}
            >
              {voiceRecording ? t('doneSpeaking') : t('tapToSpeak')}
            </Button>
          </span>
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="h-12 w-12 shrink-0 rounded-2xl"
            aria-label="Return to typed chat"
            onClick={onExitVoiceMode}
          >
            <Keyboard className="h-5 w-5" aria-hidden />
          </Button>
        </div>
        <AiDisclaimer className="mx-auto mt-2 max-w-lg justify-center" />
      </div>
    </>
  )
}
