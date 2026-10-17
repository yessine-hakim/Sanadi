'use client'

import { useTranslations } from 'next-intl'
import { HeartHandshake } from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { SanadiPastSessions } from '@/components/psychology/sanadi-past-sessions'
import { LanguagePicker } from './session-pickers'
import type { PreferredSessionLang } from './session-helpers'

/** What doctors and caregivers see: the companion is for patients only. */
export function CareTeamNotice() {
  const t = useTranslations('psychology')
  return (
    <div className="relative min-h-[calc(100dvh-6rem)]">
      <div
        className="pointer-events-none absolute inset-x-0 top-0 h-48 bg-linear-to-b from-primary/[0.07] via-primary/2 to-transparent"
        aria-hidden
      />
      <div className="relative mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
        <header className="mb-8 max-w-2xl space-y-3">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-primary">{t('clinicalCompanion')}</p>
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">Sanadi</h1>
          <p className="text-base leading-relaxed text-muted-foreground">{t('notPatientDesc')}</p>
        </header>
        <Card className="max-w-xl border-border/80 shadow-md shadow-black/5">
          <CardHeader>
            <CardTitle>{t('careTeamAccessTitle')}</CardTitle>
            <CardDescription>{t('careTeamAccessDesc')}</CardDescription>
          </CardHeader>
          <CardContent>
            <p className="text-sm leading-relaxed text-muted-foreground">{t('careTeamAccessContent')}</p>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

/** Before a visit: language, camera opt-in, the start button, and past sessions. */
export function SessionIntro({
  preferredSessionLang,
  onLanguageChange,
  cameraOptIn,
  onCameraOptInChange,
  startingSession,
  onBegin,
  chatError,
  patientId,
  historyRefreshKey,
}: {
  preferredSessionLang: PreferredSessionLang
  onLanguageChange: (next: PreferredSessionLang) => void
  cameraOptIn: boolean
  onCameraOptInChange: (on: boolean) => void
  startingSession: boolean
  onBegin: () => void
  chatError: string | null
  patientId: number
  historyRefreshKey: number
}) {
  const t = useTranslations('psychology')
  return (
    <div className="relative mx-auto max-w-6xl space-y-8 px-4 py-8 sm:px-6 sm:py-10">
      <header className="max-w-2xl space-y-3">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-primary">{t('mentalWellness')}</p>
        <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">Sanadi</h1>
        <p className="text-base leading-relaxed text-muted-foreground">{t('calmCompanion')}</p>
      </header>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,1.15fr)_minmax(280px,0.95fr)] lg:items-start">
        <Card className="overflow-hidden border-border/80 shadow-md shadow-black/5">
          <CardHeader className="space-y-0 border-b bg-linear-to-br from-muted/50 to-muted/10 pb-5 pt-6">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-primary/15 text-primary ring-1 ring-primary/20">
                <HeartHandshake className="h-6 w-6" aria-hidden />
              </div>
              <div className="min-w-0 space-y-2">
                <CardTitle className="text-xl sm:text-2xl">{t('beginVisitTitle')}</CardTitle>
                <CardDescription className="text-sm leading-relaxed sm:text-base">
                  {t('beginVisitDesc')}
                </CardDescription>
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-6 p-5 sm:p-6">
            <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
              <span className="rounded-full border border-border/60 bg-muted/30 px-3 py-1">{t('cbtGuidedSupport')}</span>
              <span className="rounded-full border border-border/60 bg-muted/30 px-3 py-1">{t('safetyAwareRouting')}</span>
              <span className="rounded-full border border-border/60 bg-muted/30 px-3 py-1">{t('cameraOptional')}</span>
            </div>
            <div className="space-y-2">
              <p className="text-xs font-medium text-muted-foreground">{t('sessionLanguage')}</p>
              <LanguagePicker value={preferredSessionLang} onChange={onLanguageChange} />
              <p className="text-[0.7rem] leading-snug text-muted-foreground">{t('chooseBefore')}</p>
            </div>
            <div className="flex items-center justify-between gap-4 rounded-xl border border-border/60 bg-muted/15 px-4 py-3">
              <div className="min-w-0">
                <p className="text-sm font-medium">{t('startWithCamera')}</p>
                <p className="text-[0.7rem] leading-snug text-muted-foreground">{t('cameraOptInDesc')}</p>
              </div>
              <Switch checked={cameraOptIn} onCheckedChange={onCameraOptInChange} aria-label="Enable camera when session starts" />
            </div>
            <Button size="lg" className="w-full sm:w-auto sm:px-10" onClick={onBegin} disabled={startingSession}>
              {startingSession ? t('starting') : t('beginSession')}
            </Button>
            {chatError ? <p className="text-sm text-destructive">{chatError}</p> : null}
          </CardContent>
        </Card>

        {patientId > 0 ? (
          <SanadiPastSessions patientId={patientId} refreshKey={historyRefreshKey} className="lg:sticky lg:top-24" />
        ) : (
          <Card className="border-dashed border-border/80 bg-muted/20 p-6 text-sm text-muted-foreground shadow-sm">
            {t('patientProfileLoading')}
          </Card>
        )}
      </div>
    </div>
  )
}
