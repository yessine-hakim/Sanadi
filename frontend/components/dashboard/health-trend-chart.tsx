'use client'

import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from 'recharts'
import type { TierCounts } from '@/lib/dashboard-api'

type TrendPoint = { date: string } & TierCounts

export type TierSeries = { key: keyof TierCounts; label: string; color: string }

/** Patients per risk tier over time, stacked so the total is the patients assessed so far. */
export default function HealthTrendChart({ data, series }: { data: TrendPoint[]; series: TierSeries[] }) {
  return (
    <ResponsiveContainer width="100%" height={300}>
      <AreaChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="date" stroke="var(--muted-foreground)" />
        <YAxis stroke="var(--muted-foreground)" allowDecimals={false} />
        <Tooltip
          contentStyle={{
            backgroundColor: 'var(--card)',
            border: '1px solid var(--border)',
            borderRadius: '8px',
          }}
        />
        <Legend />
        {series.map((s) => (
          <Area
            key={s.key}
            type="monotone"
            dataKey={s.key}
            stackId="tiers"
            stroke={s.color}
            fill={s.color}
            fillOpacity={0.6}
            name={s.label}
            // one day of data gives the area no width: draw the point itself
            dot={data.length === 1 ? { r: 5, fill: s.color, stroke: s.color } : false}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  )
}
