'use client'

import { useEffect, useId, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { AlertCircle, Trash2 } from 'lucide-react'
import { useLocale, useTranslations } from 'next-intl'
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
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
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { errorDetail } from '@/lib/error-detail'
import type { GlucoseDays, GlucoseReading } from '@/lib/glucose-api'
import {
  GLUCOSE_MAX_MGDL,
  GLUCOSE_MIN_MGDL,
  TARGET_HIGH_MGDL,
  TARGET_LOW_MGDL,
  glucoseRange,
  isFutureTime,
  loadUnit,
  parseReading,
  saveUnit,
  toChartPoints,
  toDisplay,
  toLocalInputValue,
  type GlucoseRange,
  type GlucoseUnit,
} from '@/lib/glucose-format'
import { useAddGlucose, useDeleteGlucose, useGlucose } from '@/lib/queries/glucose'

const WINDOWS: GlucoseDays[] = [7, 14, 30]
const CONTEXTS: GlucoseReading['context'][] = ['fasting', 'before_meal', 'after_meal', 'bedtime', 'other']
const UNITS: { id: GlucoseUnit; label: string }[] = [
  { id: 'mgdl', label: 'mg/dL' },
  { id: 'mmol', label: 'mmol/L' },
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
  const formId = useId()
  const [days, setDays] = useState<GlucoseDays>(14)
  const [unit, setUnit] = useState<GlucoseUnit>('mgdl')
  const query = useGlucose(patientId, days)
  const add = useAddGlucose(patientId)
  const remove = useDeleteGlucose(patientId)

  const [value, setValue] = useState('')
  const [context, setContext] = useState<GlucoseReading['context']>('other')
  const [time, setTime] = useState(() => toLocalInputValue(new Date()))
  const [note, setNote] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [pendingDelete, setPendingDelete] = useState<GlucoseReading | null>(null)
  const [deleteError, setDeleteError] = useState(false)

  // Read after mount so the server and first client render agree.
  useEffect(() => {
    setUnit(loadUnit())
  }, [])

  const unitLabel = UNITS.find((u) => u.id === unit)!.label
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
  const pct = (n: number | null) => (n === null ? DASH : pctFmt.format(n / 100))
  const dateTime = useMemo(
    () => new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }),
    [locale],
  )
  const dayLabel = useMemo(() => {
    const df = new Intl.DateTimeFormat(locale, { month: 'short', day: 'numeric' })
    return (iso: string) => df.format(new Date(`${iso}T00:00:00`))
  }, [locale])

  const points = useMemo(
    () =>
      toChartPoints(query.data?.daily ?? [], unit).map((p) => ({ ...p, range: [p.min, p.max] })),
    [query.data, unit],
  )

  const chooseUnit = (next: GlucoseUnit) => {
    // Keep a half-typed value meaning the same thing in the new unit.
    const mg = parseReading(value, unit)
    if (mg !== null) setValue(String(toDisplay(mg, next)))
    setUnit(next)
    saveUnit(next)
  }

  const resetForm = () => {
    setValue('')
    setNote('')
    setTime(toLocalInputValue(new Date()))
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    setSaved(false)
    const mgDl = parseReading(value, unit)
    if (mgDl === null) {
      setFormError(
        t('form.errValue', {
          min: fmt(toDisplay(GLUCOSE_MIN_MGDL, unit)),
          max: fmt(toDisplay(GLUCOSE_MAX_MGDL, unit)),
          unit: unitLabel,
        }),
      )
      return
    }
    const when = new Date(time)
    if (!time || Number.isNaN(when.getTime())) {
      setFormError(t('form.errTime'))
      return
    }
    if (isFutureTime(when)) {
      setFormError(t('form.errFuture'))
      return
    }
    setFormError(null)
    add.mutate(
      {
        mg_dl: mgDl,
        measured_at: when.toISOString(),
        context,
        ...(note.trim() ? { note: note.trim() } : {}),
      },
      {
        onSuccess: () => {
          resetForm()
          setSaved(true)
        },
        onError: (err) =>
          setFormError(/already recorded/i.test(errorDetail(err)) ? t('form.duplicate') : t('form.saveError')),
      },
    )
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
  const bandLow = toDisplay(TARGET_LOW_MGDL, unit)
  const bandHigh = toDisplay(TARGET_HIGH_MGDL, unit)
  const pad = unit === 'mmol' ? 0.5 : 10 // axis padding, in the display unit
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
                  {pct(summary.pct_in_range)}
                </Tile>
                <Tile label={t('tiles.mean')} hint={t('tiles.meanHint')}>
                  {summary.mean_mg_dl === null ? DASH : `${show(summary.mean_mg_dl)} ${unitLabel}`}
                </Tile>
                <Tile label={t('tiles.cv')} hint={t('tiles.cvHint')}>
                  {pct(summary.cv_pct)}
                </Tile>
                <Tile label={t('tiles.count')} hint={t('tiles.countHint')}>
                  {fmt(summary.count)}
                </Tile>
                <Tile label={t('tiles.lows')}>
                  <span className="block text-sm font-normal">
                    {t('tiles.below', { threshold: fmt(toDisplay(70, unit)), unit: unitLabel, pct: pct(summary.pct_below_70) })}
                  </span>
                  <span className="block text-sm font-normal">
                    {t('tiles.below', { threshold: fmt(toDisplay(54, unit)), unit: unitLabel, pct: pct(summary.pct_below_54) })}
                  </span>
                </Tile>
                <Tile label={t('tiles.highs')}>
                  <span className="block text-sm font-normal">
                    {t('tiles.above', { threshold: fmt(toDisplay(180, unit)), unit: unitLabel, pct: pct(summary.pct_above_180) })}
                  </span>
                  <span className="block text-sm font-normal">
                    {t('tiles.above', { threshold: fmt(toDisplay(250, unit)), unit: unitLabel, pct: pct(summary.pct_above_250) })}
                  </span>
                </Tile>
                {summary.gmi !== null ? (
                  <Tile label={t('tiles.gmi')} hint={t('tiles.gmiHint')}>
                    {pct(summary.gmi)}
                  </Tile>
                ) : null}
              </div>
              <p className="text-xs text-muted-foreground">{t('sharesNote')}</p>

              <div>
                <h3 className="mb-2 text-sm font-semibold">{t('chart.title')}</h3>
                {/* Charts keep a left-to-right time axis in every language. */}
                <div dir="ltr" role="img" aria-label={chartLabel}>
                  <ResponsiveContainer width="100%" height={280}>
                    <ComposedChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <XAxis
                        dataKey="date"
                        tickFormatter={dayLabel}
                        interval="preserveStartEnd"
                        minTickGap={24}
                        stroke="var(--muted-foreground)"
                        tick={{ fontSize: 12 }}
                      />
                      <YAxis
                        width={44}
                        allowDecimals={unit === 'mmol'}
                        domain={[
                          (min: number) => Math.max(0, Math.floor(Math.min(min, bandLow) - pad)),
                          (max: number) => Math.ceil(Math.max(max, bandHigh) + pad),
                        ]}
                        stroke="var(--muted-foreground)"
                        tick={{ fontSize: 12 }}
                      />
                      <ReferenceArea y1={bandLow} y2={bandHigh} fill="var(--health-success)" fillOpacity={0.14} />
                      <Tooltip
                        labelFormatter={(label) => dayLabel(String(label))}
                        formatter={(v) =>
                          Array.isArray(v) ? `${fmt(Number(v[0]))}–${fmt(Number(v[1]))}` : fmt(Number(v))
                        }
                        contentStyle={{
                          backgroundColor: 'var(--card)',
                          color: 'var(--card-foreground)',
                          border: '1px solid var(--border)',
                          borderRadius: '8px',
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: 12 }} />
                      <Area
                        type="monotone"
                        dataKey="range"
                        name={t('chart.range')}
                        stroke="none"
                        fill="var(--health-info)"
                        fillOpacity={0.18}
                        isAnimationActive={false}
                      />
                      <Line
                        type="monotone"
                        dataKey="mean"
                        name={t('chart.mean')}
                        stroke="var(--health-info)"
                        strokeWidth={2}
                        dot={{ r: 3, fill: 'var(--health-info)' }}
                        isAnimationActive={false}
                      />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
                <p className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                  <span aria-hidden className="inline-block h-3 w-3 rounded-sm bg-health-success/30" />
                  {t('chart.target', { low: fmt(bandLow), high: fmt(bandHigh), unit: unitLabel })}
                </p>
              </div>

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

      {canWrite ? (
        <Card>
          <CardHeader>
            <CardTitle>{t('form.title')}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <form onSubmit={onSubmit} noValidate className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor={`${formId}-value`}>{t('form.value', { unit: unitLabel })}</Label>
                <Input
                  id={`${formId}-value`}
                  inputMode="decimal"
                  autoComplete="off"
                  value={value}
                  onChange={(e) => setValue(e.target.value)}
                  aria-invalid={formError !== null && parseReading(value, unit) === null}
                  aria-describedby={formError ? `${formId}-error` : undefined}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${formId}-context`}>{t('form.context')}</Label>
                <Select value={context} onValueChange={(v) => setContext(v as GlucoseReading['context'])}>
                  <SelectTrigger id={`${formId}-context`} className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {CONTEXTS.map((c) => (
                      <SelectItem key={c} value={c}>
                        {t(`context.${c}`)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${formId}-time`}>{t('form.time')}</Label>
                <Input
                  id={`${formId}-time`}
                  type="datetime-local"
                  value={time}
                  onChange={(e) => setTime(e.target.value)}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${formId}-note`}>{t('form.note')}</Label>
                <Input
                  id={`${formId}-note`}
                  maxLength={255}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              </div>
              <div className="space-y-2 sm:col-span-2">
                {formError ? (
                  <p id={`${formId}-error`} role="alert" className="text-sm text-destructive">
                    {formError}
                  </p>
                ) : null}
                {saved && !formError ? (
                  <p role="status" className="text-sm text-health-success">
                    {t('form.saved')}
                  </p>
                ) : null}
                <Button type="submit" disabled={add.isPending}>
                  {add.isPending ? t('form.saving') : t('form.submit')}
                </Button>
              </div>
            </form>
            {importSlot}
          </CardContent>
        </Card>
      ) : null}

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
