'use client'

import type { Dispatch, RefObject, SetStateAction } from 'react'
import { useTranslations } from 'next-intl'
import { CameraOff, Headphones, Mic, SendHorizonal, Sparkles, Square, Video, Volume2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { AiDisclaimer } from '@/components/ai-disclaimer'
import { useAuth } from '@/components/auth-context'
import { cn } from '@/lib/utils'
import type { ChatEntry, ThoughtRecord } from './session-helpers'

const EMPTY_RECORD: ThoughtRecord = { event: '', thought: '', feeling: '', reframe: '' }

function ThoughtRecordCard({
  id,
  records,
  setRecords,
}: {
  id: string
  records: Record<string, ThoughtRecord>
  setRecords: Dispatch<SetStateAction<Record<string, ThoughtRecord>>>
}) {
  const t = useTranslations('psychology')
  const field = (key: keyof ThoughtRecord, label: string) => (
    <>
      <label className="block text-xs text-muted-foreground">{label}</label>
      <textarea
        className="w-full rounded-xl border bg-background p-2 text-sm"
        value={records[id]?.[key] || ''}
        onChange={(e) => setRecords((old) => ({ ...old, [id]: { ...(old[id] || EMPTY_RECORD), [key]: e.target.value } }))}
      />
    </>
  )
  return (
    <div className="w-[min(42rem,90vw)] rounded-[1.25rem] border border-border bg-card/80 p-4 shadow-sm">
      <p className="mb-3 text-sm font-medium">{t('thoughtRecord')}</p>
      <div className="space-y-2">
        {field('event', t('whatHappened'))}
        {field('thought', t('whatIThought'))}
        {field('feeling', t('howItFelt'))}
        {field('reframe', t('anotherWay'))}
      </div>
    </div>
  )
}

/** Typed chat: the transcript and the composer (mic, camera, text, voice mode, send). */
export function SessionChatView({
  scrollRef,
  chat,
  thoughtRecordByMessage,
  setThoughtRecordByMessage,
  cameraOn,
  onToggleCamera,
  micListening,
  onToggleMic,
  input,
  onInputChange,
  onSubmit,
  onVoiceMode,
  loading,
  startingSession,
  voiceRecording,
  chatError,
  onListen,
  speakingMessageId,
  onStopSpeaking,
}: {
  scrollRef: RefObject<HTMLDivElement | null>
  chat: ChatEntry[]
  thoughtRecordByMessage: Record<string, ThoughtRecord>
  setThoughtRecordByMessage: Dispatch<SetStateAction<Record<string, ThoughtRecord>>>
  cameraOn: boolean
  onToggleCamera: () => void
  micListening: boolean
  onToggleMic: () => void
  input: string
  onInputChange: (value: string) => void
  onSubmit: () => void
  onVoiceMode: () => void
  loading: boolean
  startingSession: boolean
  voiceRecording: boolean
  chatError: string | null
  /** Speaks one assistant reply; omitted when spoken replies are off. */
  onListen?: (entry: ChatEntry) => void
  speakingMessageId: string | null
  onStopSpeaking: () => void
}) {
  const t = useTranslations('psychology')
  const { user } = useAuth()
  const cameraOk = !!user?.consent?.camera
  const voiceOk = !!user?.consent?.voice
  return (
    <>
      <main ref={scrollRef} className={cn('relative z-10 flex-1 overflow-y-auto px-3 py-4 md:px-5', cameraOn && 'pt-20 sm:pt-4')}>
        <div className="mx-auto flex w-full max-w-5xl gap-4">
          <div className="mx-auto flex min-w-0 max-w-2xl flex-1 flex-col gap-3.5">
            {chat.map((entry, i) => (
              <div
                key={entry.id}
                title={new Date(entry.createdAt).toLocaleString()}
                className={`flex w-full ${entry.role === 'assistant' ? 'justify-start' : 'justify-end'}`}
              >
                {entry.kind === 'thought_record' ? (
                  <ThoughtRecordCard id={entry.id} records={thoughtRecordByMessage} setRecords={setThoughtRecordByMessage} />
                ) : entry.role === 'assistant' ? (
                  <div className="flex max-w-[90%] items-start gap-2.5">
                    <div className="mt-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[color:var(--sanadi-chat-assistant)] shadow-md ring-1 ring-border">
                      <Sparkles className="h-4 w-4 text-primary" />
                    </div>
                    <div className="rounded-[1.65rem] border border-border/80 bg-[color:var(--sanadi-chat-assistant)] px-5 py-3.5 text-left text-[1.02rem] leading-relaxed text-foreground shadow-md ring-1 ring-black/[0.03] dark:ring-white/[0.06]">
                      {entry.content}
                    </div>
                    {/* loading lasts until the newest reply finishes streaming; never speak (and cache) a partial reply */}
                    {voiceOk && onListen && entry.content && entry.kind !== 'error' && !(loading && i === chat.length - 1) ? (
                      entry.id === speakingMessageId ? (
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          className="mt-1 h-9 w-9 shrink-0 rounded-full"
                          aria-label={t('stopSpeaking')}
                          title={t('stopSpeaking')}
                          onClick={onStopSpeaking}
                        >
                          <Square className="h-4 w-4" aria-hidden />
                        </Button>
                      ) : (
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          className="mt-1 h-9 w-9 shrink-0 rounded-full"
                          aria-label={t('listen')}
                          title={t('listen')}
                          onClick={() => onListen(entry)}
                        >
                          <Volume2 className="h-4 w-4" aria-hidden />
                        </Button>
                      )
                    ) : null}
                  </div>
                ) : (
                  <div className="max-w-[84%] rounded-[1.65rem] border border-border/80 bg-[color:var(--sanadi-chat-patient)] px-4 py-3 text-left text-sm leading-relaxed text-foreground shadow-md ring-1 ring-black/[0.03] dark:ring-white/[0.06]">
                    {entry.content}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      </main>

      <footer className="relative z-[80] shrink-0 border-t border-border/30 bg-[color:var(--sanadi-shell-bg)] px-3 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <div className="mx-auto flex w-full max-w-2xl flex-wrap items-end justify-center gap-2">
          <div className="flex gap-1 rounded-2xl border border-border/50 bg-muted/25 p-1">
            <span title={voiceOk ? undefined : t('enableInSettings')}>
              <Button
                type="button"
                size="icon"
                variant={micListening ? 'secondary' : 'ghost'}
                className="h-11 w-11 shrink-0 rounded-xl sm:h-12 sm:w-12 sm:rounded-2xl"
                aria-label={micListening ? 'Stop microphone' : 'Start microphone'}
                disabled={!voiceOk}
                onClick={() => onToggleMic()}
              >
                <Mic className="h-5 w-5" aria-hidden />
              </Button>
            </span>
            <span title={cameraOk ? undefined : t('enableInSettings')}>
              <Button
                type="button"
                size="icon"
                variant={cameraOn ? 'secondary' : 'ghost'}
                className="h-11 w-11 shrink-0 rounded-xl sm:h-12 sm:w-12 sm:rounded-2xl"
                aria-label={cameraOn ? 'Turn camera off' : 'Turn camera on'}
                aria-pressed={cameraOn}
                disabled={!cameraOk}
                onClick={onToggleCamera}
              >
                {cameraOn ? <CameraOff className="h-5 w-5" aria-hidden /> : <Video className="h-5 w-5" aria-hidden />}
              </Button>
            </span>
          </div>
          <textarea
            value={input}
            placeholder={t('sayAnything')}
            rows={1}
            className="min-h-11 min-w-[min(100%,14rem)] max-h-40 flex-[1_1_12rem] resize-y rounded-2xl border border-border bg-background px-3 py-2.5 text-sm outline-none sm:min-h-12 sm:py-3"
            onChange={(event) => onInputChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                onSubmit()
              }
            }}
          />
          <div className="flex gap-1 rounded-2xl border border-border/50 bg-muted/25 p-1">
            <span title={voiceOk ? undefined : t('enableInSettings')}>
              <Button
                type="button"
                size="icon"
                variant="ghost"
                className="h-11 w-11 shrink-0 rounded-xl sm:h-12 sm:w-12 sm:rounded-2xl"
                aria-label="Turn on voice mode"
                disabled={loading || startingSession || !voiceOk}
                onClick={onVoiceMode}
              >
                <Headphones className="h-5 w-5" aria-hidden />
              </Button>
            </span>
            <Button
              type="button"
              size="icon"
              className="h-11 w-11 shrink-0 rounded-xl sm:h-12 sm:w-12 sm:rounded-2xl"
              aria-label="Send message"
              onClick={onSubmit}
              disabled={loading || startingSession || !input.trim() || voiceRecording}
            >
              <SendHorizonal className="h-5 w-5" aria-hidden />
            </Button>
          </div>
        </div>
        {!(cameraOk && voiceOk) && (
          <p className="mx-auto mt-2 max-w-2xl text-center text-xs text-muted-foreground">{t('enableInSettings')}</p>
        )}
        {chatError ? (
          <p className="mx-auto mt-2 max-w-2xl text-center text-xs text-muted-foreground">{chatError}</p>
        ) : null}
        <AiDisclaimer className="mx-auto mt-2 max-w-2xl justify-center" />
      </footer>
    </>
  )
}
