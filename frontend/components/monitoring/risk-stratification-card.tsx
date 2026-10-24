'use client'

import {
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  CheckCircle2,
  Info,
  Lightbulb,
  OctagonAlert,
  Target,
  type LucideIcon,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { AiDisclaimer } from '@/components/ai-disclaimer'
import type { RiskStratification } from '@/lib/monitoring-api'

const TIER_THEME: Record<
  string,
  { label: string; Icon: LucideIcon; cardBg: string; tierBg: string; tierText: string; pulse: boolean }
> = {
  low: {
    label: 'LOW',
    Icon: CheckCircle2,
    cardBg: 'bg-health-success/5 border-health-success/30',
    tierBg: 'bg-linear-to-br from-health-success to-health-success/70',
    tierText: 'text-white',
    pulse: false,
  },
  high: {
    label: 'HIGH',
    Icon: AlertTriangle,
    cardBg: 'bg-health-danger/5 border-health-danger/30',
    tierBg: 'bg-linear-to-br from-health-danger to-health-danger/70',
    tierText: 'text-white',
    pulse: false,
  },
  critical: {
    label: 'CRITICAL',
    Icon: OctagonAlert,
    cardBg: 'bg-destructive/5 border-destructive/40',
    tierBg: 'bg-linear-to-br from-destructive to-destructive/70',
    tierText: 'text-white',
    pulse: true,
  },
}

function trendBadge(trend: RiskStratification['trend'], delta: number | null) {
  const Icon = trend === 'worsening' ? ArrowUp : trend === 'improving' ? ArrowDown : ArrowRight
  const cls =
    trend === 'worsening'
      ? 'bg-destructive/10 text-destructive border-destructive/20'
      : trend === 'improving'
        ? 'bg-health-success/10 text-health-success border-health-success/20'
        : 'bg-muted text-muted-foreground border-border'
  const text =
    trend === 'first'
      ? 'First assessment'
      : `${trend.charAt(0).toUpperCase() + trend.slice(1)}${delta !== null ? ` (${delta > 0 ? '+' : ''}${(delta * 100).toFixed(1)}%)` : ''}`
  return (
    <Badge variant="outline" className={`${cls} flex items-center gap-1`}>
      <Icon className="h-3.5 w-3.5" />
      {text}
    </Badge>
  )
}

export function RiskStratificationCard({
  data,
  loading,
  error,
}: {
  data: RiskStratification | null
  loading: boolean
  error: string | null
}) {
  if (loading) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Target className="h-5 w-5 text-primary" />
            Current Risk Assessment
          </CardTitle>
          <CardDescription>Loading…</CardDescription>
        </CardHeader>
      </Card>
    )
  }

  if (error) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Target className="h-5 w-5 text-primary" />
            Current Risk Assessment
          </CardTitle>
          <CardDescription className="text-destructive">{error}</CardDescription>
        </CardHeader>
      </Card>
    )
  }

  if (!data || !data.current) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Target className="h-5 w-5 text-primary" />
            Current Risk Assessment
          </CardTitle>
          <CardDescription>
            No risk assessment yet. The AI will compute one once the patient signs up or has their
            first scan.
          </CardDescription>
        </CardHeader>
      </Card>
    )
  }

  const cur = data.current
  const theme = TIER_THEME[cur.tier] ?? TIER_THEME.low
  const TierIcon = theme.Icon
  const probabilityPct = (cur.score * 100).toFixed(1)
  const confidencePct = (cur.confidence * 100).toFixed(0)

  return (
    <Card className={`border-2 ${theme.cardBg}`}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Target className="h-5 w-5 text-primary" />
          Current Risk Assessment
        </CardTitle>
        <CardDescription>AI-fused diabetes risk based on all available signals.</CardDescription>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-6 lg:flex-row lg:items-stretch">
          {/* Big tier badge */}
          <div
            className={`relative flex h-44 w-44 shrink-0 flex-col items-center justify-center gap-2 rounded-2xl shadow-lg ring-2 ring-white/20 ${theme.tierBg} ${theme.tierText} ${theme.pulse ? 'animate-pulse' : ''}`}
          >
            <TierIcon className="h-14 w-14 drop-shadow-md opacity-95" strokeWidth={1.75} aria-hidden />
            <span className="text-lg font-bold tracking-wide">{theme.label}</span>
          </div>

          {/* Metrics */}
          <div className="flex flex-1 flex-col justify-center gap-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded-lg border bg-background/60 p-3">
                <p className="text-xs text-muted-foreground">Diabetes probability</p>
                <p className="mt-1 text-2xl font-bold">{probabilityPct}%</p>
              </div>
              <div className="rounded-lg border bg-background/60 p-3">
                <p className="text-xs text-muted-foreground">AI confidence</p>
                <p className="mt-1 text-2xl font-bold">{confidencePct}%</p>
                <p className="text-[10px] text-muted-foreground">
                  Based on {cur.n_models_used} {cur.n_models_used === 1 ? 'signal' : 'signals'}
                </p>
              </div>
              <div className="rounded-lg border bg-background/60 p-3">
                <p className="text-xs text-muted-foreground mb-1">Trend vs last</p>
                {trendBadge(data.trend, data.delta_score)}
              </div>
              <div className="rounded-lg border bg-background/60 p-3">
                <p className="text-xs text-muted-foreground">Last updated</p>
                <p className="mt-1 text-sm font-medium">{cur.relative_time}</p>
              </div>
            </div>

            <div className="rounded-lg border border-primary/30 bg-primary/5 p-3">
              <p className="flex items-center gap-2 text-xs font-semibold text-primary">
                <Lightbulb className="h-4 w-4" />
                Recommendation
              </p>
              <p className="mt-1 text-sm">{cur.recommendation}</p>
            </div>

            {cur.override_reason ? (
              <div className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 flex gap-2">
                <AlertTriangle className="h-4 w-4 text-destructive shrink-0 mt-0.5" />
                <div>
                  <p className="text-xs font-semibold text-destructive">Clinical override active</p>
                  <p className="mt-1 text-xs text-foreground/90">{cur.override_reason}</p>
                </div>
              </div>
            ) : null}

            {cur.reasons && cur.reasons.length > 0 ? (
              <div className="rounded-lg border bg-background/60 p-3">
                <p className="flex items-center gap-2 text-xs font-semibold">
                  <Info className="h-3.5 w-3.5 text-muted-foreground" />
                  Why this tier?
                </p>
                <ul className="mt-2 space-y-1 text-xs text-muted-foreground list-disc pl-5">
                  {cur.reasons.map((reason, idx) => (
                    <li key={idx}>{reason}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        </div>
        <AiDisclaimer className="mt-4" />
      </CardContent>
    </Card>
  )
}
