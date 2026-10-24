'use client'

import {
  ArrowRight,
  Bell,
  CircleDashed,
  Heart,
  Layers,
  Minus,
  TrendingDown,
  TrendingUp,
  type LucideIcon,
} from 'lucide-react'
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { tierStep } from '@/lib/ada-category'
import type { DiseaseProgression } from '@/lib/monitoring-api'

const TIER_COLOR: Record<string, string> = {
  low: '#16a34a',       // green-600
  high: '#ea580c',      // orange-600
  critical: '#dc2626',  // red-600
}

const TIER_LABEL: Record<string, string> = {
  low: 'LOW',
  high: 'HIGH',
  critical: 'CRITICAL',
}

const TIER_BY_STEP = ['LOW', 'HIGH', 'CRITICAL']

const TREND_THEME: Record<
  string,
  { label: string; Icon: LucideIcon; cls: string; chartColor: string; description: string }
> = {
  worsening: {
    label: 'WORSENING',
    Icon: TrendingUp,
    cls: 'bg-destructive text-white',
    chartColor: '#dc2626',
    description: 'Patient condition is deteriorating — immediate clinical attention recommended.',
  },
  improving: {
    label: 'IMPROVING',
    Icon: TrendingDown,
    cls: 'bg-health-success text-white',
    chartColor: '#16a34a',
    description: 'Patient condition is improving — current management is effective.',
  },
  stable: {
    label: 'STABLE',
    Icon: Minus,
    cls: 'bg-muted text-foreground',
    chartColor: 'hsl(var(--primary))',
    description: 'Patient condition is stable — continue current monitoring schedule.',
  },
  first: {
    label: 'FIRST',
    Icon: CircleDashed,
    cls: 'bg-muted text-muted-foreground',
    chartColor: 'hsl(var(--primary))',
    description: 'First assessment recorded — at least 2 are needed to establish a trend.',
  },
}

export function DiseaseProgressionTracker({
  data,
  loading,
  error,
}: {
  data: DiseaseProgression | null
  loading: boolean
  error: string | null
}) {
  if (loading) {
    return <p className="text-sm text-muted-foreground">Loading progression…</p>
  }
  if (error) {
    return <p className="text-sm text-destructive">{error}</p>
  }
  if (!data || data.assessments.length === 0) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <TrendingUp className="h-5 w-5" />
            Disease Progression Tracker
          </CardTitle>
          <CardDescription>
            No risk assessments yet. Trends appear here as soon as the AI runs at least 2 fusions
            for this patient.
          </CardDescription>
        </CardHeader>
      </Card>
    )
  }

  const trendTheme = TREND_THEME[data.trend] ?? TREND_THEME.first
  const TrendIcon = trendTheme.Icon
  const last = data.assessments[data.assessments.length - 1]

  // The Y axis is the tier (Low, High, Critical) as steps; no scores are shown.
  const chartData = data.assessments.map((a, idx) => ({
    label: idx === data.assessments.length - 1 ? 'Latest' : a.relative_time,
    step: tierStep(a.tier),
    tier: a.tier,
    date: new Date(a.assessed_at).toLocaleDateString(),
  }))

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <TrendingUp className="h-5 w-5 text-primary" />
          Disease Progression Tracker
        </CardTitle>
        <CardDescription>
          AI-monitored health trends over time, flagging worsening, stable, or improving conditions.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {/* Hero: big trend flag + summary */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[260px_1fr]">
          <div
            className={`flex flex-col items-center justify-center gap-2 rounded-2xl p-6 shadow-md ring-2 ring-white/15 ${trendTheme.cls}`}
          >
            <TrendIcon className="h-14 w-14 drop-shadow-md opacity-95" strokeWidth={1.75} aria-hidden />
            <span className="text-lg font-bold tracking-wide">{trendTheme.label}</span>
            <span className="mt-1 text-xs opacity-90">
              {data.n_assessments ?? 0} {(data.n_assessments ?? 0) === 1 ? 'assessment' : 'assessments'}
              {data.period_days && data.period_days > 0
                ? ` over ${data.period_days} day${data.period_days > 1 ? 's' : ''}`
                : ''}
            </span>
          </div>

          <div className="rounded-lg border bg-background/60 p-4">
            <p className="text-sm font-medium">{trendTheme.description}</p>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <div>
                <p className="text-xs text-muted-foreground">Tier escalations</p>
                <p className="mt-0.5 text-base font-bold">{data.tier_escalations ?? 0}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Active alerts</p>
                <p className="mt-0.5 text-base font-bold">{data.active_alerts_count ?? 0}</p>
              </div>
            </div>
          </div>
        </div>

        {/* Tier timeline chart */}
        {chartData.length >= 2 ? (
          <div className="rounded-lg border bg-background p-4">
            <p className="mb-2 text-sm font-medium">Risk tier timeline</p>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 12, right: 16, left: -8, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
                  <XAxis dataKey="label" tick={{ fontSize: 10 }} className="text-muted-foreground" />
                  <YAxis
                    type="number"
                    domain={[0, 2]}
                    ticks={[0, 1, 2]}
                    tick={{ fontSize: 11 }}
                    tickFormatter={(v) => TIER_BY_STEP[v] ?? ''}
                    className="text-muted-foreground"
                  />
                  <Tooltip
                    contentStyle={{ borderRadius: 8, fontSize: 12 }}
                    labelFormatter={(_, payload) => payload?.[0]?.payload?.date ?? ''}
                    formatter={(_, __, item) => [TIER_LABEL[item.payload.tier] ?? item.payload.tier, 'Tier']}
                  />
                  <Line
                    type="stepAfter"
                    dataKey="step"
                    stroke={trendTheme.chartColor}
                    strokeWidth={3}
                    dot={{ r: 5, strokeWidth: 2, fill: 'white' }}
                    activeDot={{ r: 7 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        ) : null}

        {/* Key indicators */}
        <div className="rounded-lg border bg-background p-4">
          <p className="mb-3 text-sm font-medium">Key indicators</p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {data.tier_journey && data.tier_journey.length > 0 ? (
              <div className="flex items-start gap-3">
                <Layers className="mt-0.5 h-4 w-4 text-muted-foreground" />
                <div className="min-w-0 flex-1">
                  <p className="text-xs text-muted-foreground">Tier journey</p>
                  <div className="mt-1 flex flex-wrap items-center gap-1">
                    {data.tier_journey.map((t, idx) => (
                      <span key={`${t}-${idx}`} className="flex items-center gap-1">
                        <Badge
                          variant="outline"
                          className="px-2 py-0 text-[11px]"
                          style={{ color: TIER_COLOR[t] ?? undefined, borderColor: TIER_COLOR[t] ?? undefined }}
                        >
                          {TIER_LABEL[t] ?? t.toUpperCase()}
                        </Badge>
                        {idx < (data.tier_journey?.length ?? 0) - 1 ? (
                          <ArrowRight className="h-3 w-3 text-muted-foreground" />
                        ) : null}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            ) : null}

            {data.modalities_evolution ? (
              <div className="flex items-start gap-3">
                <Heart className="mt-0.5 h-4 w-4 text-muted-foreground" />
                <div className="min-w-0 flex-1">
                  <p className="text-xs text-muted-foreground">Signals contributing</p>
                  <p className="mt-1 text-sm">
                    {data.modalities_evolution.first} → <span className="font-semibold">{data.modalities_evolution.last}</span>{' '}
                    {data.modalities_evolution.last === 1 ? 'modality' : 'modalities'}
                  </p>
                </div>
              </div>
            ) : null}

            {data.active_alerts_count !== undefined ? (
              <div className="flex items-start gap-3">
                <Bell className="mt-0.5 h-4 w-4 text-muted-foreground" />
                <div className="min-w-0 flex-1">
                  <p className="text-xs text-muted-foreground">Active alerts</p>
                  <p className="mt-1 text-sm font-semibold">{data.active_alerts_count}</p>
                </div>
              </div>
            ) : null}
          </div>
        </div>

        {/* Latest assessment summary */}
        <div className="rounded-lg border border-primary/30 bg-primary/5 p-3 text-sm">
          <p className="text-xs text-muted-foreground">Latest assessment</p>
          <p className="mt-1">
            <Badge
              variant="outline"
              className="mr-2"
              style={{ color: TIER_COLOR[last.tier] ?? undefined, borderColor: TIER_COLOR[last.tier] ?? undefined }}
            >
              {TIER_LABEL[last.tier] ?? last.tier.toUpperCase()}
            </Badge>
            {last.n_models_used > 0 ? `${last.n_models_used} ${last.n_models_used === 1 ? 'signal' : 'signals'} · ` : ''}
            {last.relative_time}
          </p>
        </div>
      </CardContent>
    </Card>
  )
}
