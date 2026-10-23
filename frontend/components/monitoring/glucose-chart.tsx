'use client'

import { memo, useMemo } from 'react'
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
import { GLUCOSE_UNIT_LABEL, type GlucoseUnit } from '@/lib/glucose-format'

export type GlucoseChartPoint = {
  date: string
  mean: number
  min: number
  max: number
  range: number[]
}

type Props = {
  points: GlucoseChartPoint[]
  unit: GlucoseUnit
  band: { low: number; high: number }
  ariaLabel: string
}

// Memoised: the parent passes stable props, so list and form updates do not redraw the chart.
export const GlucoseChart = memo(function GlucoseChart({ points, unit, band, ariaLabel }: Props) {
  const t = useTranslations('monitoring.glucose')
  const locale = useLocale()
  const unitLabel = GLUCOSE_UNIT_LABEL[unit]
  const pad = unit === 'mmol' ? 0.5 : 10 // axis padding, in the display unit
  const fmt = useMemo(() => {
    const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 })
    return (n: number) => nf.format(n)
  }, [locale])
  const dayLabel = useMemo(() => {
    const df = new Intl.DateTimeFormat(locale, { month: 'short', day: 'numeric' })
    return (iso: string) => df.format(new Date(`${iso}T00:00:00`))
  }, [locale])

  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold">{t('chart.title')}</h3>
      {/* Charts keep a left-to-right time axis in every language. */}
      <div dir="ltr" role="img" aria-label={ariaLabel}>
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
                (min: number) => Math.max(0, Math.floor(Math.min(min, band.low) - pad)),
                (max: number) => Math.ceil(Math.max(max, band.high) + pad),
              ]}
              stroke="var(--muted-foreground)"
              tick={{ fontSize: 12 }}
            />
            <ReferenceArea y1={band.low} y2={band.high} fill="var(--health-success)" fillOpacity={0.14} />
            <Tooltip
              labelFormatter={(label) => dayLabel(String(label))}
              formatter={(v) => (Array.isArray(v) ? `${fmt(Number(v[0]))}–${fmt(Number(v[1]))}` : fmt(Number(v)))}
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
        {t('chart.target', { low: fmt(band.low), high: fmt(band.high), unit: unitLabel })}
      </p>
    </div>
  )
})
