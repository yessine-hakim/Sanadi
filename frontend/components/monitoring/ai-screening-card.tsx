'use client'

import { ScanSearch } from 'lucide-react'
import { useLocale, useTranslations } from 'next-intl'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cardState } from '@/lib/ada-category'
import type { RiskStratification } from '@/lib/monitoring-api'

export function AiScreeningCard({
  data,
  loading,
  error,
}: {
  data: RiskStratification | null
  loading: boolean
  error: string | null
}) {
  const t = useTranslations('monitoring.aiScreening')
  const tm = useTranslations('monitoring')
  const locale = useLocale()
  const signals = data?.ai?.signals ?? []
  const state = cardState(loading, error, signals.length > 0)
  const description = { loading: tm('loadingRiskProfile'), error: error ?? '', empty: t('empty'), ready: t('subtitle') }[state]

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ScanSearch className="h-5 w-5 text-primary" />
          {t('title')}
        </CardTitle>
        <CardDescription className={state === 'error' ? 'text-destructive' : undefined}>{description}</CardDescription>
      </CardHeader>
      {state === 'ready' ? (
        <CardContent className="space-y-3">
          <ul className="grid gap-2 sm:grid-cols-2">
            {signals.map((s) => (
              <li key={`${s.modality}-${s.captured_at}`} className="rounded-lg border bg-background/60 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-medium">{s.label}</span>
                  <Badge variant="outline">{s.risk_label}</Badge>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  {new Date(s.captured_at).toLocaleDateString(locale)}
                </p>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground">{t('note')}</p>
        </CardContent>
      ) : null}
    </Card>
  )
}
