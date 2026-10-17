'use client'

import { Activity, AlertTriangle, Apple, Clock, Dumbbell, Flame, Loader2, Moon, Sparkles } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { ItemStatus, WeeklyWellnessPlan, WellnessDay } from '@/lib/wellness-api'
import { MealCard, SessionCard } from './wellness-item-cards'

export function DayDetail({
  day,
  onExerciseStatusChange,
  onMealStatusChange,
}: {
  day: WellnessDay
  onExerciseStatusChange: (id: number, status: ItemStatus) => Promise<void>
  onMealStatusChange: (id: number, status: ItemStatus) => Promise<void>
}) {
  const isRest = !day.exercise_sessions || day.exercise_sessions.length === 0
  const glucoseReminders = day.meals
    .flatMap(m => (m.meal_type === 'pre_workout_snack' ? ['Check glucose before workout'] : []))

  const completedExercises = day.exercise_sessions.filter(s => s.status === 'completed').length
  const completedMeals     = day.meals.filter(m => m.status === 'completed').length

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="text-base">
            {day.day_name}
            {isRest && <span className="ml-2 text-xs font-normal text-muted-foreground">— Rest day</span>}
          </CardTitle>
          <div className="flex items-center gap-2">
            {glucoseReminders.length > 0 && (
              <div className="flex items-center gap-1.5 text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-900/20 px-3 py-1 rounded-full">
                <AlertTriangle className="h-3.5 w-3.5" />
                <span className="text-xs font-medium">Glucose monitoring day</span>
              </div>
            )}
            {/* Day adherence summary */}
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              {!isRest && (
                <span className={completedExercises === day.exercise_sessions.length && day.exercise_sessions.length > 0 ? 'text-green-600 dark:text-green-400 font-medium' : ''}>
                  <Dumbbell className="inline h-3 w-3 mr-0.5" />{completedExercises}/{day.exercise_sessions.length}
                </span>
              )}
              <span className={completedMeals === day.meals.length && day.meals.length > 0 ? 'text-green-600 dark:text-green-400 font-medium' : ''}>
                <Apple className="inline h-3 w-3 mr-0.5" />{completedMeals}/{day.meals.length}
              </span>
            </div>
          </div>
        </div>
      </CardHeader>
      <CardContent>
        <Tabs defaultValue={isRest ? 'meals' : 'exercise'}>
          <TabsList className="mb-4">
            <TabsTrigger value="exercise" className="flex items-center gap-1.5">
              <Dumbbell className="h-3.5 w-3.5" />Exercise
              {!isRest && <Badge variant="secondary" className="ml-1 text-[10px] px-1.5 py-0">{day.exercise_sessions.length}</Badge>}
            </TabsTrigger>
            <TabsTrigger value="meals" className="flex items-center gap-1.5">
              <Apple className="h-3.5 w-3.5" />Meals
              <Badge variant="secondary" className="ml-1 text-[10px] px-1.5 py-0">{day.meals.length}</Badge>
            </TabsTrigger>
          </TabsList>

          <TabsContent value="exercise">
            {isRest ? (
              <div className="flex flex-col items-center justify-center py-10 text-center">
                <Moon className="h-10 w-10 text-muted-foreground/40 mb-3" />
                <p className="text-sm font-medium">Rest day</p>
                <p className="text-xs text-muted-foreground mt-1">No exercise scheduled — focus on recovery and nutrition.</p>
              </div>
            ) : (
              <div className="space-y-3">
                {day.exercise_sessions.map(s => (
                  <SessionCard key={s.id} s={s} onStatusChange={onExerciseStatusChange} />
                ))}
              </div>
            )}
          </TabsContent>

          <TabsContent value="meals">
            {day.meals.length === 0 ? (
              <p className="text-sm text-muted-foreground py-6 text-center">No meals generated for this day.</p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {day.meals.map(m => (
                  <MealCard key={m.id} m={m} onStatusChange={onMealStatusChange} />
                ))}
              </div>
            )}
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  )
}

// ── Week summary bar ──────────────────────────────────────────────────────────

export function WeekSummaryBar({ plan }: { plan: WeeklyWellnessPlan }) {
  const s = plan.week_summary
  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
      {[
        { label: 'Active days',    value: s.total_active_days    ?? '—', icon: Activity },
        { label: 'Exercise load',  value: s.total_load_minutes ? `${s.total_load_minutes} min` : '—', icon: Clock },
        { label: 'Avg calories',   value: s.avg_daily_calories  ? `${Math.round(s.avg_daily_calories)} kcal` : '—', icon: Flame },
        { label: 'Avg carbs/day',  value: s.avg_daily_carbs_g   ? `${Math.round(s.avg_daily_carbs_g)}g` : '—', icon: Apple },
      ].map(({ label, value, icon: Icon }) => (
        <div key={label} className="rounded-lg border border-border bg-card p-3">
          <div className="flex items-center gap-2 text-muted-foreground mb-1">
            <Icon className="h-4 w-4" />
            <span className="text-xs">{label}</span>
          </div>
          <p className="text-lg font-bold">{value}</p>
        </div>
      ))}
    </div>
  )
}

// ── Loading skeleton ──────────────────────────────────────────────────────────

export function WellnessSkeleton() {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-20 rounded-lg" />
        ))}
      </div>
      <div className="flex gap-3 overflow-hidden">
        {Array.from({ length: 7 }).map((_, i) => (
          <Skeleton key={i} className="w-52 h-52 shrink-0 rounded-xl" />
        ))}
      </div>
    </div>
  )
}

// ── Generating overlay ────────────────────────────────────────────────────────

export function GeneratingState() {
  return (
    <div className="flex flex-col items-center justify-center py-20 space-y-4">
      <div className="relative">
        <Sparkles className="h-12 w-12 text-primary/30" />
        <Loader2 className="h-6 w-6 text-primary animate-spin absolute top-3 left-3" />
      </div>
      <div className="text-center space-y-1">
        <p className="font-medium">Generating your wellness plan…</p>
        <p className="text-sm text-muted-foreground">Building exercise schedule then calibrating meals to each day&apos;s load. This takes ~60 seconds.</p>
      </div>
      <Progress value={undefined} className="w-48 h-1" />
    </div>
  )
}
