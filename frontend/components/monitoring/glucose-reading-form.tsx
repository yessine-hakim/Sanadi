'use client'

import { useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useLocale, useTranslations } from 'next-intl'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { errorDetail } from '@/lib/error-detail'
import type { GlucoseReading } from '@/lib/glucose-api'
import {
  GLUCOSE_MAX_MGDL,
  GLUCOSE_MIN_MGDL,
  GLUCOSE_UNIT_LABEL,
  isFutureTime,
  parseReading,
  resolveMeasuredAt,
  toDisplay,
  type GlucoseUnit,
} from '@/lib/glucose-format'
import { useAddGlucose } from '@/lib/queries/glucose'

const CONTEXTS: GlucoseReading['context'][] = ['fasting', 'before_meal', 'after_meal', 'bedtime', 'other']

// Owns all typing state, so keystrokes do not re-render the chart or the readings list.
export function GlucoseReadingForm({
  patientId,
  unit,
  importSlot,
}: {
  patientId: string
  unit: GlucoseUnit
  importSlot?: ReactNode
}) {
  const t = useTranslations('monitoring.glucose')
  const locale = useLocale()
  const formId = useId()
  const timeRef = useRef<HTMLInputElement>(null)
  const add = useAddGlucose(patientId)
  const unitLabel = GLUCOSE_UNIT_LABEL[unit]
  const fmt = useMemo(() => {
    const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 })
    return (n: number) => nf.format(n)
  }, [locale])

  const [value, setValue] = useState('')
  const [context, setContext] = useState<GlucoseReading['context']>('other')
  // Empty means "now", resolved at submit so a form left open does not save a stale time.
  const [time, setTime] = useState('')
  const [note, setNote] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  // Keep a half-typed value meaning the same thing when the unit toggles.
  const [shownUnit, setShownUnit] = useState(unit)
  if (shownUnit !== unit) {
    const mg = parseReading(value, shownUnit)
    if (mg !== null) setValue(String(toDisplay(mg, unit)))
    setShownUnit(unit)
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
    const when = resolveMeasuredAt(time, timeRef.current?.validity.badInput ?? false)
    if (!when) {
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
          setValue('')
          setNote('')
          setTime('')
          setSaved(true)
        },
        onError: (err) =>
          setFormError(/already recorded/i.test(errorDetail(err)) ? t('form.duplicate') : t('form.saveError')),
      },
    )
  }

  return (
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
              ref={timeRef}
              type="datetime-local"
              value={time}
              onChange={(e) => setTime(e.target.value)}
              aria-describedby={`${formId}-time-hint`}
            />
            <p id={`${formId}-time-hint`} className="text-xs text-muted-foreground">
              {t('form.timeNowHint')}
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor={`${formId}-note`}>{t('form.note')}</Label>
            <Input id={`${formId}-note`} maxLength={255} value={note} onChange={(e) => setNote(e.target.value)} />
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
  )
}
