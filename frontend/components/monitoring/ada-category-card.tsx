'use client'

import { AlertTriangle, ArrowDown, ArrowRight, ArrowUp, Info, Stethoscope, type LucideIcon } from 'lucide-react'
import { useLocale, useTranslations } from 'next-intl'
import { Link } from '@/i18n/navigation'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { categoryTheme, describeEvidence, needsProfileResave, olderThanMonths, showsHba1cCaveat, showsScreeningLine, showsUndatedNote, type Tone } from '@/lib/ada-category'
import type { AdaEvidence, RiskStratification } from '@/lib/monitoring-api'

const TONE_BADGE: Record<Tone, string> = {
  success: 'bg-health-success/10 text-health-success border-health-success/30',
  warning: 'bg-health-warning/10 text-health-warning border-health-warning/30',
  danger: 'bg-destructive/10 text-destructive border-destructive/30',
  muted: 'bg-muted text-muted-foreground border-border',
}
const TONE_CARD: Record<Tone, string> = {
  success: 'border-health-success/30',
  warning: 'border-health-warning/40',
  danger: 'border-destructive/40',
  muted: 'border-border',
}
const UNIT: Record<string, string> = { hba1c: '%', fpg: 'mg/dL', ogtt2h: 'mg/dL' }
const TREND_ICON: Record<RiskStratification['trend'], LucideIcon> = {
  first: ArrowRight,
  worsening: ArrowUp,
  improving: ArrowDown,
  stable: ArrowRight,
}

function Shell({ children, description, destructive }: { children?: React.ReactNode; description?: string; destructive?: boolean }) {
  const t = useTranslations('monitoring.ada')
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Stethoscope className="h-5 w-5 text-primary" />
          {t('title')}
        </CardTitle>
        {description ? <CardDescription className={destructive ? 'text-destructive' : undefined}>{description}</CardDescription> : null}
      </CardHeader>
      {children}
    </Card>
  )
}

function EvidenceRow({ item, ignored, showBand }: { item: AdaEvidence; ignored?: boolean; showBand: boolean }) {
  const t = useTranslations('monitoring.ada')
  const locale = useLocale()
  const { kindKey, band } = describeEvidence(item)
  const date = new Date(`${item.on}T00:00:00`).toLocaleDateString(locale)
  return (
    <li className={`rounded-lg border bg-background/60 p-3 ${ignored ? 'opacity-70' : ''}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-sm font-medium">{t(kindKey)}</span>
        <span className="text-lg font-bold">
          {item.value} <span className="text-xs font-normal text-muted-foreground">{UNIT[item.kind]}</span>
        </span>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        {date} · {t(`source.${item.source}`)}
        {showBand && band ? ` · ${t(`band.${band}`)}` : ''}
      </p>
      {item.kind === 'hba1c' && !ignored && olderThanMonths(item.on, 3) ? (
        <p className="mt-1 text-xs text-health-warning">{t('hba1cOld')}</p>
      ) : null}
    </li>
  )
}

export function AdaCategoryCard({
  data,
  loading,
  error,
  canEdit,
}: {
  data: RiskStratification | null
  loading: boolean
  error: string | null
  canEdit: boolean
}) {
  const t = useTranslations('monitoring.ada')
  const tm = useTranslations('monitoring')
  if (loading) return <Shell description={tm('loadingRiskProfile')} />
  if (error) return <Shell description={error} destructive />
  if (!data?.ada) return <Shell description={t('empty')} />
  const ada = data.ada

  const { tone, labelKey } = categoryTheme(ada.category)
  const known = ada.category === 'known_diabetes'
  const TrendIcon = TREND_ICON[data.trend]
  const override = data.current?.override_reason

  return (
    <Card className={`border-2 ${TONE_CARD[tone]}`}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Stethoscope className="h-5 w-5 text-primary" />
          {t('title')}
        </CardTitle>
        <CardDescription>{t('subtitle')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <Badge variant="outline" className={`px-3 py-1 text-base font-semibold ${TONE_BADGE[tone]}`}>
            {tm(labelKey)}
          </Badge>
          <Badge variant="outline" className="flex items-center gap-1 bg-muted text-muted-foreground">
            <TrendIcon className="h-3.5 w-3.5" aria-hidden />
            {t(`trend.${data.trend}`)}
          </Badge>
        </div>

        {override ? (
          <div className="flex gap-2 rounded-lg border border-destructive/40 bg-destructive/5 p-3">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" aria-hidden />
            <div>
              <p className="text-xs font-semibold text-destructive">{t('override')}</p>
              <p className="mt-1 text-xs">{override}</p>
            </div>
          </div>
        ) : null}

        {needsProfileResave(ada, canEdit) ? (
          <p className="rounded-lg border border-health-warning/40 bg-health-warning/10 p-3 text-sm">
            {t('resavePrompt')}{' '}
            <Link prefetch={false} href="/dashboard/profile" className="font-medium underline">
              {t('resaveLink')}
            </Link>
          </p>
        ) : null}

        {ada.counted.length > 0 ? (
          <div>
            <p className="mb-2 text-xs font-semibold text-muted-foreground">
              {known ? t('latestValues') : t('evidence')}
            </p>
            <ul className="grid gap-2 sm:grid-cols-2">
              {ada.counted.map((item) => (
                <EvidenceRow key={`${item.kind}-${item.on}-${item.source}-${item.dated ? 'dated' : 'undated'}`} item={item} showBand={!known} />
              ))}
            </ul>
          </div>
        ) : null}

        {ada.discordant ? (
          <p className="rounded-lg border border-health-warning/40 bg-health-warning/10 p-3 text-sm">{t('discordant')}</p>
        ) : null}
        {showsUndatedNote(ada) ? <p className="text-xs text-muted-foreground">{t('undatedNote')}</p> : null}
        {showsHba1cCaveat(ada) ? <p className="text-xs text-muted-foreground">{t('hba1cInterference')}</p> : null}

        {ada.ignored_profile.length > 0 ? (
          <div>
            <p className="mb-2 text-xs text-muted-foreground">{t('ignoredProfile')}</p>
            <ul className="grid gap-2 sm:grid-cols-2">
              {ada.ignored_profile.map((item) => (
                <EvidenceRow key={`${item.kind}-${item.on}-${item.dated ? 'dated' : 'undated'}-ignored`} item={item} showBand={false} ignored />
              ))}
            </ul>
          </div>
        ) : null}

        <div className="rounded-lg border border-primary/30 bg-primary/5 p-3">
          <p className="text-xs font-semibold text-primary">{t('nextStep')}</p>
          <p className="mt-1 text-sm">{t(`nextSteps.${ada.next_step_key}`)}</p>
        </div>

        {ada.meter_nudge ? (
          <p className="rounded-lg border border-health-warning/40 bg-health-warning/10 p-3 text-sm">{t('meterNudge')}</p>
        ) : null}

        {showsScreeningLine(ada) ? (
          <div className="rounded-lg border bg-background/60 p-3 text-sm">
            <p>{t('screeningLine')}</p>
            <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
              {ada.screening.reasons.map((r) => (
                <li key={r}>{t(`screeningReason.${r}`)}</li>
              ))}
            </ul>
          </div>
        ) : null}

        <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          {t('disclaimer')}
        </p>
      </CardContent>
    </Card>
  )
}
