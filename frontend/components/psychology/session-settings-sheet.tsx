'use client'

import { useMemo } from 'react'
import { useTranslations } from 'next-intl'
import { ChevronDown, SlidersHorizontal } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { Switch } from '@/components/ui/switch'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { Separator } from '@/components/ui/separator'
import { useAuth } from '@/components/auth-context'
import { SanadiMoodRing } from '@/components/psychology/sanadi-mood-ring'
import type { PsychologyMessageResult } from '@/lib/psychology-api'
import { cn } from '@/lib/utils'
import { SanadiAvatarPicker } from './session-pickers'
import {
  buildRecognitionDebugText,
  resolveProfilePhotoUrl,
  type LiveEmotion,
  type RecognitionSentHints,
} from './session-helpers'

type DisplayEmotion = { label: LiveEmotion['label']; confidence: number } | null

/** Visit settings: who and which visit, mood, companion avatar, camera, and the recognition debug readout. */
export function SessionSettingsSheet({
  open,
  onOpenChange,
  debugOpen,
  onDebugOpenChange,
  visitOrdinal,
  displayEmotion,
  distressScore,
  sanadiAvatarPath,
  onSelectAvatar,
  cameraOn,
  onStartCamera,
  onStopCamera,
  speakReplies,
  onSpeakRepliesChange,
  liveEmotion,
  lastRecognitionSentHints,
  latestResult,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  debugOpen: boolean
  onDebugOpenChange: (open: boolean) => void
  visitOrdinal: number
  displayEmotion: DisplayEmotion
  distressScore: number | undefined
  sanadiAvatarPath: string
  onSelectAvatar: (path: string) => void
  cameraOn: boolean
  onStartCamera: () => void
  onStopCamera: () => void
  speakReplies: boolean
  onSpeakRepliesChange: (on: boolean) => void
  liveEmotion: LiveEmotion | null
  lastRecognitionSentHints: RecognitionSentHints | null
  latestResult: PsychologyMessageResult | null
}) {
  const t = useTranslations('psychology')
  const { user } = useAuth()
  const displayNameLine = useMemo(() => {
    const name = (user?.full_name || '').trim()
    return name || 'You'
  }, [user?.full_name])
  const profilePhotoUrl = useMemo(() => resolveProfilePhotoUrl(user?.profile_picture), [user?.profile_picture])
  const avatarInitials = useMemo(() => {
    const parts = displayNameLine.split(/\s+/).filter(Boolean)
    if (!parts.length) return '?'
    if (parts.length === 1) return parts[0]!.slice(0, 2).toUpperCase()
    const a = parts[0]![0]!
    const b = parts[parts.length - 1]![0]!
    return `${a}${b}`.toUpperCase()
  }, [displayNameLine])
  const recognitionDebugText = useMemo(
    () => buildRecognitionDebugText(liveEmotion, lastRecognitionSentHints, latestResult),
    [liveEmotion, lastRecognitionSentHints, latestResult],
  )

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-8 gap-1.5 rounded-full px-2.5 text-xs md:h-9 md:px-3"
          aria-label="Visit settings: camera and recognition debug"
        >
          <SlidersHorizontal className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="hidden sm:inline">{t('settingsBtn')}</span>
        </Button>
      </SheetTrigger>
      <SheetContent
        side="right"
        className="flex h-full w-full max-w-full flex-col gap-0 overflow-hidden border-l border-border/80 bg-background p-0 sm:max-w-md"
      >
        <div className="shrink-0 bg-linear-to-br from-primary/[0.09] via-muted/40 to-background px-6 pb-6 pt-10">
          <p className="text-[0.65rem] font-semibold uppercase tracking-[0.2em] text-primary">Sanadi</p>
          <SheetTitle className="mt-1.5 text-left text-xl font-bold tracking-tight">{t('visitSettingsTitle')}</SheetTitle>
          <SheetDescription className="mt-2 text-left text-sm leading-relaxed text-muted-foreground">
            {t('visitSettingsDesc')}
          </SheetDescription>
        </div>

        <div className="flex min-h-0 flex-1 flex-col gap-0 overflow-y-auto overscroll-contain px-4 pb-12 pt-1">
          <div className="flex gap-4 rounded-2xl border border-border/80 bg-card p-4 shadow-md shadow-black/[0.04]">
            <Avatar className="h-14 w-14 shrink-0 border-2 border-background shadow-md ring-2 ring-primary/15">
              {profilePhotoUrl ? (
                <AvatarImage src={profilePhotoUrl} alt="" className="object-cover" />
              ) : null}
              <AvatarFallback className="text-base font-semibold">{avatarInitials}</AvatarFallback>
            </Avatar>
            <div className="min-w-0 flex-1 pt-0.5">
              <p className="text-lg font-semibold leading-snug tracking-tight">{displayNameLine}</p>
              <p className="mt-2 inline-flex items-center rounded-full border border-border/60 bg-muted/40 px-2.5 py-1 text-[0.7rem] font-medium text-muted-foreground">
                {t('visitLabel', { ordinal: visitOrdinal })}
                <span className="mx-1.5 text-border">·</span>
                {new Date().toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}
              </p>
            </div>
          </div>

          <Separator className="my-5 bg-border/60" />

          <div className="rounded-2xl border border-border/80 bg-card/95 p-4 shadow-sm">
            <p className="text-[0.65rem] font-semibold uppercase tracking-wide text-muted-foreground">{t('moodLabel')}</p>
            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{t('moodDesc')}</p>
            <div className="mt-4 flex justify-center">
              <SanadiMoodRing
                emotion={displayEmotion?.label ?? null}
                distressScore={distressScore}
                confidence={displayEmotion?.confidence ?? null}
                className="h-20 w-20 rounded-full shadow-lg ring-4 ring-primary/15"
              />
            </div>
          </div>

          <Separator className="my-5 bg-border/60" />

          <div className="rounded-2xl border border-border/80 bg-card/95 p-4 shadow-sm">
            <p className="text-[0.65rem] font-semibold uppercase tracking-wide text-muted-foreground">
              {t('companionAvatar')}
            </p>
            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{t('companionAvatarDesc')}</p>
            <div className="mt-4 max-h-[min(52vh,24rem)] overflow-y-auto overscroll-contain pe-1">
              <SanadiAvatarPicker value={sanadiAvatarPath} onChange={onSelectAvatar} />
            </div>
          </div>

          <Separator className="my-5 bg-border/60" />

          <div className="rounded-2xl border border-border/80 bg-card/95 p-4 shadow-sm">
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <p className="text-[0.65rem] font-semibold uppercase tracking-wide text-muted-foreground">{t('cameraLabel')}</p>
                <p className="mt-1.5 text-sm font-semibold leading-snug">{t('cameraPreview')}</p>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                  {cameraOn ? t('cameraOnDesc') : t('cameraOffDesc')}
                </p>
              </div>
              <Switch
                checked={cameraOn}
                aria-label="Camera preview"
                onCheckedChange={(on) => {
                  if (on) onStartCamera()
                  else onStopCamera()
                }}
              />
            </div>
          </div>

          <Separator className="my-5 bg-border/60" />

          <div className="rounded-2xl border border-border/80 bg-card/95 p-4 shadow-sm">
            <div className="flex items-center justify-between gap-4">
              <p className="text-sm font-semibold leading-snug">{t('speakReplies')}</p>
              <Switch
                checked={speakReplies}
                aria-label={t('speakReplies')}
                disabled={!user?.consent?.voice}
                onCheckedChange={onSpeakRepliesChange}
              />
            </div>
          </div>

          <Separator className="my-5 bg-border/60" />

          <div className="rounded-2xl border border-border/80 bg-muted/20 p-1 shadow-sm">
            <Collapsible open={debugOpen} onOpenChange={onDebugOpenChange}>
              <CollapsibleTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  className="flex h-12 w-full items-center justify-between rounded-xl px-3 text-left text-sm font-medium hover:bg-muted/60"
                >
                  <span>{t('recognitionDebug')}</span>
                  <ChevronDown
                    className={cn('h-4 w-4 shrink-0 text-muted-foreground transition-transform', debugOpen && 'rotate-180')}
                  />
                </Button>
              </CollapsibleTrigger>
              <CollapsibleContent className="px-3 pb-4 pt-0 data-[state=closed]:animate-none">
                <p className="mb-2 text-xs leading-relaxed text-muted-foreground">{t('recognitionDebugDesc')}</p>
                <pre className="max-h-[min(50vh,22rem)] overflow-auto rounded-xl border border-border/80 bg-background p-3 font-mono text-[0.65rem] leading-relaxed text-foreground whitespace-pre-wrap wrap-break-word">
                  {recognitionDebugText}
                </pre>
              </CollapsibleContent>
            </Collapsible>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  )
}
