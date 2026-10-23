'use client'

import { memo, useMemo } from 'react'
import { AlertCircle, ArrowDown, ArrowUp, Minus } from 'lucide-react'
import { useLocale, useTranslations } from 'next-intl'
import { Line, LineChart, ResponsiveContainer, YAxis } from 'recharts'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import {
  analyteNameKey,
  directionKey,
  labDecimals,
  targetKey,
  type LabDirection,
  type LabTarget,
} from '@/lib/lab-trends-format'
import { useLabTrends } from '@/lib/queries/glucose'

const DIRECTION_ICON = { up: ArrowUp, down: ArrowDown, flat: Minus } as const
// Above and below are both "worth asking about"; the text label carries the meaning, the dot only supports it.
const TARGET_DOT: Record<LabTarget, string> = {
  within: 'bg-health-success',
  above: 'bg-health-warning',
  below: 'bg-health-warning',
}

type SparkProps = { values: number[]; ariaLabel: string }

// Memoised: the parent passes a stable array per analyte, so a refetch with the same data does not redraw.
const Sparkline = memo(function Sparkline({ values, ariaLabel }: SparkProps) {
  const data = useMemo(() => values.map((v, i) => ({ i, v })), [values])
  return (
    // Charts keep a left-to-right time axis in every language.
    <div dir="ltr" role="img" aria-label={ariaLabel} className="h-10 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 4, right: 6, bottom: 4, left: 6 }} accessibilityLayer={false}>
          <YAxis hide domain={['auto', 'auto']} />
          <Line
            type="monotone"
            dataKey="v"
            stroke="var(--health-info)"
            strokeWidth={2}
            dot={{ r: 2.5, fill: 'var(--health-info)', stroke: 'var(--health-info)' }}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
})

export function LabTrendsCard({ patientId }: { patientId: string }) {
  const t = useTranslations('monitoring.labTrends')
  const locale = useLocale()
  const query = useLabTrends(patientId)
  const date = useMemo(() => new Intl.DateTimeFormat(locale, { dateStyle: 'medium' }), [locale])

  const rows = useMemo(
    () =>
      (query.data?.analytes ?? []).map((a) => {
        const digits = labDecimals(a.analyte)
        const nf = new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits })
        return {
          a,
          nf,
          values: a.series.map((p) => p.value),
          nameKey: analyteNameKey(a.analyte),
          last: a.series[a.series.length - 1],
          direction: a.direction as LabDirection | null,
          target: a.target_status as LabTarget | null,
        }
      }),
    [query.data, locale],
  )

  if (!patientId) {
    return (
      <Card className="border-dashed">
        <CardContent className="py-10 text-center text-sm text-muted-foreground">{t('pickPatient')}</CardContent>
      </Card>
    )
  }

  const data = query.data

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {query.isPending ? (
          <div role="status" className="space-y-3">
            <p className="text-sm text-muted-foreground">{t('loading')}</p>
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : query.isError || !data ? (
          <Alert variant="destructive">
            <AlertCircle aria-hidden />
            <AlertDescription className="flex flex-wrap items-center gap-3">
              <span>{t('loadError')}</span>
              <Button type="button" size="sm" variant="outline" onClick={() => void query.refetch()}>
                {t('retry')}
              </Button>
            </AlertDescription>
          </Alert>
        ) : (
          <>
            {rows.length === 0 ? (
              <div className="rounded-lg border border-dashed p-6 text-center">
                <p className="font-medium">{t('emptyTitle')}</p>
                <p className="mt-1 text-sm text-muted-foreground">{t('emptyHint')}</p>
              </div>
            ) : (
              <>
                <ul className="divide-y rounded-lg border">
                  {rows.map(({ a, nf, values, nameKey, last, direction, target }) => {
                    const name = nameKey ? t(nameKey) : a.label
                    const dKey = directionKey(direction)
                    const tKey = targetKey(target)
                    const DirIcon = direction ? DIRECTION_ICON[direction] : null
                    const latest = nf.format(a.latest)
                    return (
                      <li
                        key={a.analyte}
                        className="grid gap-3 p-3 sm:grid-cols-[minmax(0,1fr)_9rem_minmax(0,1fr)] sm:items-center"
                      >
                        <div className="min-w-0">
                          <p className="break-words text-sm font-medium">{name}</p>
                          <p className="text-xl font-semibold tabular-nums">
                            <span className="sr-only">{t('latest')}: </span>
                            {latest} <span className="text-xs font-normal text-muted-foreground">{a.unit}</span>
                          </p>
                          {last ? (
                            <p className="text-xs text-muted-foreground">
                              <time dateTime={last.observed_at}>
                                {t('asOf', { date: date.format(new Date(last.observed_at)) })}
                              </time>
                            </p>
                          ) : null}
                        </div>
                        <Sparkline
                          values={values}
                          ariaLabel={t('chartAria', {
                            name,
                            count: values.length,
                            low: nf.format(Math.min(...values)),
                            high: nf.format(Math.max(...values)),
                            unit: a.unit,
                            latest,
                          })}
                        />
                        <div className="min-w-0 space-y-1 text-sm">
                          {dKey && DirIcon ? (
                            <p className="flex items-center gap-1.5">
                              <DirIcon className="h-4 w-4 shrink-0" aria-hidden />
                              {t(dKey)}
                            </p>
                          ) : null}
                          {tKey && target ? (
                            <p className="flex items-center gap-1.5">
                              <span aria-hidden className={`h-2.5 w-2.5 shrink-0 rounded-full ${TARGET_DOT[target]}`} />
                              {t(tKey)}
                            </p>
                          ) : null}
                        </div>
                      </li>
                    )
                  })}
                </ul>
                <p className="text-xs text-muted-foreground">{t('targetNote')}</p>
              </>
            )}
            {data.skipped > 0 ? (
              <p role="status" className="text-sm text-muted-foreground">
                {t('skipped', { count: data.skipped })}
              </p>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  )
}
