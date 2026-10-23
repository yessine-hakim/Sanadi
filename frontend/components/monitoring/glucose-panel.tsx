'use client'

import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { AlertCircle, Trash2 } from 'lucide-react'
import { useLocale, useTranslations } from 'next-intl'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import type { GlucoseDays, GlucoseReading } from '@/lib/glucose-api'
import {
  GLUCOSE_UNIT_LABEL,
  TARGET_HIGH_MGDL,
  TARGET_LOW_MGDL,
  glucoseRange,
  loadUnit,
  saveUnit,
  toChartPoints,
  toDisplay,
  type GlucoseRange,
  type GlucoseUnit,
} from '@/lib/glucose-format'
import { GlucoseChart } from '@/components/monitoring/glucose-chart'
import { GlucoseReadingForm } from '@/components/monitoring/glucose-reading-form'
import { useDeleteGlucose, useGlucose } from '@/lib/queries/glucose'

const WINDOWS: GlucoseDays[] = [7, 14, 30]
const UNITS: { id: GlucoseUnit; label: string }[] = [
  { id: 'mgdl', label: GLUCOSE_UNIT_LABEL.mgdl },
  { id: 'mmol', label: GLUCOSE_UNIT_LABEL.mmol },
]
const RANGE_DOT: Record<GlucoseRange, string> = {
  veryLow: 'bg-health-danger',
  low: 'bg-health-warning',
  inRange: 'bg-health-success',
  high: 'bg-health-warning',
  veryHigh: 'bg-health-danger',
}
const DASH = '—'

function Segmented<T extends string | number>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: { id: T; label: string }[]
  value: T
  onChange: (id: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex items-center gap-1 rounded-lg border p-1">
      {options.map((o) => (
        <Button
          key={String(o.id)}
          type="button"
          size="sm"
          variant={o.id === value ? 'default' : 'ghost'}
          aria-pressed={o.id === value}
          onClick={() => onChange(o.id)}
        >
          {o.label}
        </Button>
      ))}
    </div>
  )
}

function Tile({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-lg border bg-card p-3">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <div className="mt-1 text-xl font-semibold tabular-nums">{children}</div>
      {hint ? <p className="mt-1 text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  )
}

export function GlucosePanel({
  patientId,
  canWrite,
  importSlot,
}: {
  patientId: string
  canWrite: boolean
  importSlot?: ReactNode
}) {
  const t = useTranslations('monitoring.glucose')
  const locale = useLocale()
  const [days, setDays] = useState<GlucoseDays>(14)
  const [unit, setUnit] = useState<GlucoseUnit>('mgdl')
  const query = useGlucose(patientId, days)
  const remove = useDeleteGlucose(patientId)

  const [pendingDelete, setPendingDelete] = useState<GlucoseReading | null>(null)
  const [deleteError, setDeleteError] = useState(false)

  // Read after mount so the server and first client render agree.
  useEffect(() => {
    setUnit(loadUnit())
  }, [])

  const unitLabel = GLUCOSE_UNIT_LABEL[unit]
  const fmt = useMemo(() => {
    const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 })
    return (n: number) => nf.format(n)
  }, [locale])
  // mg/dL shows whole numbers; toDisplay already rounds mmol/L to one decimal.
  const show = (mgdl: number) => fmt(unit === 'mgdl' ? Math.round(mgdl) : toDisplay(mgdl, unit))
  const pctFmt = useMemo(
    () => new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }),
    [locale],
  )
  // Percent values arrive as 0-100; 0 is a real value, only null means no data.
  const pct = (n: number) => pctFmt.format(n / 100)
  // A bare dash says nothing to a screen reader, so name the reason.
  const noData = (
    <span role="img" aria-label={t('noData')} title={t('noData')}>
      {DASH}
    </span>
  )
  const pctOrNoData = (n: number | null) => (n === null ? noData : pct(n))
  const line = (key: 'below' | 'above', threshold: number, share: number | null) =>
    share === null
      ? t('noData')
      : t(`tiles.${key}`, { threshold: fmt(toDisplay(threshold, unit)), unit: unitLabel, pct: pct(share) })
  const dateTime = useMemo(
    () => new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }),
    [locale],
  )
  const points = useMemo(
    () =>
      toChartPoints(query.data?.daily ?? [], unit).map((p) => ({ ...p, range: [p.min, p.max] })),
    [query.data, unit],
  )

  const bandLow = toDisplay(TARGET_LOW_MGDL, unit)
  const bandHigh = toDisplay(TARGET_HIGH_MGDL, unit)
  const band = useMemo(() => ({ low: bandLow, high: bandHigh }), [bandLow, bandHigh])

  const chooseUnit = (next: GlucoseUnit) => {
    setUnit(next)
    saveUnit(next)
  }

  const confirmDelete = () => {
    if (!pendingDelete) return
    setDeleteError(false)
    remove.mutate(pendingDelete.id, {
      onSuccess: () => setPendingDelete(null),
      onError: () => setDeleteError(true),
    })
  }

  if (!patientId) {
    return (
      <Card className="border-dashed">
        <CardContent className="py-10 text-center text-sm text-muted-foreground">{t('pickPatient')}</CardContent>
      </Card>
    )
  }

  const data = query.data
  const summary = data?.summary
  const means = points.map((p) => p.mean)
  const chartLabel =
    means.length > 0
      ? t('chart.aria', {
          days,
          low: fmt(Math.min(...means)),
          high: fmt(Math.max(...means)),
          unit: unitLabel,
          count: points.length,
          bandLow: fmt(bandLow),
          bandHigh: fmt(bandHigh),
        })
      : ''

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{t('title')}</CardTitle>
          <CardDescription>{t('description')}</CardDescription>
          <div className="flex flex-wrap items-center gap-3 pt-2">
            <Segmented
              label={t('period')}
              options={WINDOWS.map((d) => ({ id: d, label: t('days', { days: d }) }))}
              value={days}
              onChange={setDays}
            />
            <Segmented label={t('unit')} options={UNITS} value={unit} onChange={chooseUnit} />
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          {query.isPending ? (
            <div role="status" className="space-y-3">
              <p className="text-sm text-muted-foreground">{t('loading')}</p>
              <Skeleton className="h-40 w-full" />
            </div>
          ) : query.isError || !data || !summary ? (
            <Alert variant="destructive">
              <AlertCircle aria-hidden />
              <AlertDescription className="flex flex-wrap items-center gap-3">
                <span>{t('loadError')}</span>
                <Button type="button" size="sm" variant="outline" onClick={() => void query.refetch()}>
                  {t('retry')}
                </Button>
              </AlertDescription>
            </Alert>
          ) : summary.count === 0 ? (
            <div className="rounded-lg border border-dashed p-6 text-center">
              <p className="font-medium">{t('emptyTitle')}</p>
              <p className="mt-1 text-sm text-muted-foreground">
                {canWrite ? t('emptyHintPatient') : t('emptyHintOther')}
              </p>
            </div>
          ) : (
            <>
              <div className="grid gap-3 min-[420px]:grid-cols-2 lg:grid-cols-4">
                <Tile
                  label={t('tiles.inRange')}
                  hint={t('tiles.inRangeHint', { low: fmt(bandLow), high: fmt(bandHigh), unit: unitLabel })}
                >
                  {pctOrNoData(summary.pct_in_range)}
                </Tile>
                <Tile label={t('tiles.mean')} hint={t('tiles.meanHint')}>
                  {summary.mean_mg_dl === null ? noData : `${show(summary.mean_mg_dl)} ${unitLabel}`}
                </Tile>
                <Tile label={t('tiles.cv')} hint={t('tiles.cvHint')}>
                  {pctOrNoData(summary.cv_pct)}
                </Tile>
                <Tile label={t('tiles.count')} hint={t('tiles.countHint')}>
                  {fmt(summary.count)}
                </Tile>
                <Tile label={t('tiles.lows')}>
                  <span className="block text-sm font-normal">
                    {line('below', 70, summary.pct_below_70)}
                  </span>
                  <span className="block text-sm font-normal">
                    {line('below', 54, summary.pct_below_54)}
                  </span>
                </Tile>
                <Tile label={t('tiles.highs')}>
                  <span className="block text-sm font-normal">
                    {line('above', 180, summary.pct_above_180)}
                  </span>
                  <span className="block text-sm font-normal">
                    {line('above', 250, summary.pct_above_250)}
                  </span>
                </Tile>
                {summary.gmi !== null ? (
                  <Tile label={t('tiles.gmi')} hint={t('tiles.gmiHint')}>
                    {pct(summary.gmi)}
                  </Tile>
                ) : null}
              </div>
              <p className="text-xs text-muted-foreground">{t('sharesNote')}</p>

              <GlucoseChart points={points} unit={unit} band={band} ariaLabel={chartLabel} />

              <div>
                <h3 className="mb-2 text-sm font-semibold">{t('readings.title')}</h3>
                <ul className="divide-y rounded-lg border">
                  {data.items.map((r) => {
                    const range = glucoseRange(r.mg_dl)
                    return (
                      <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 p-3">
                        <span className="min-w-20 text-lg font-semibold tabular-nums">
                          {show(r.mg_dl)} <span className="text-xs font-normal text-muted-foreground">{unitLabel}</span>
                        </span>
                        <span className="inline-flex items-center gap-1.5 text-sm">
                          <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${RANGE_DOT[range]}`} />
                          {t(`range.${range}`)}
                        </span>
                        <span className="min-w-0 flex-1 text-sm text-muted-foreground">
                          {t(`context.${r.context}`)} · {dateTime.format(new Date(r.measured_at))} · {t(`source.${r.source}`)}
                          {r.note ? <span className="block break-words">{r.note}</span> : null}
                        </span>
                        {canWrite ? (
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            aria-label={t('readings.delete')}
                            title={t('readings.delete')}
                            onClick={() => {
                              setDeleteError(false)
                              setPendingDelete(r)
                            }}
                          >
                            <Trash2 aria-hidden />
                          </Button>
                        ) : null}
                      </li>
                    )
                  })}
                </ul>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {canWrite ? <GlucoseReadingForm patientId={patientId} unit={unit} importSlot={importSlot} /> : null}

      <Dialog open={pendingDelete !== null} onOpenChange={(open) => !open && !remove.isPending && setPendingDelete(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('readings.deleteTitle')}</DialogTitle>
            <DialogDescription>
              {pendingDelete
                ? t('readings.deleteBody', {
                    value: show(pendingDelete.mg_dl),
                    unit: unitLabel,
                    time: dateTime.format(new Date(pendingDelete.measured_at)),
                  })
                : null}
            </DialogDescription>
          </DialogHeader>
          {deleteError ? (
            <p role="alert" className="text-sm text-destructive">
              {t('readings.deleteError')}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={remove.isPending} onClick={() => setPendingDelete(null)}>
              {t('readings.cancel')}
            </Button>
            <Button type="button" variant="destructive" disabled={remove.isPending} onClick={confirmDelete}>
              {remove.isPending ? t('readings.deleting') : t('readings.deleteConfirm')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
