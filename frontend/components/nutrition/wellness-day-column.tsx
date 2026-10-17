'use client'

import { Activity, Apple, Check, ChevronRight, Loader2, Moon, RefreshCw, Zap } from 'lucide-react'

import type { WellnessDay } from '@/lib/wellness-api'
import { dayDate, exerciseTypeColor, intensityColor } from './wellness-style'

export function DayColumn({
  day, weekStart, selected, regenLoading, regenDisabled,
  onSelect, onRegen,
}: {
  day: WellnessDay
  weekStart: string
  selected: boolean
  regenLoading: boolean
  regenDisabled: boolean
  onSelect: () => void
  onRegen: () => void
}) {
  const isRest   = !day.exercise_sessions || day.exercise_sessions.length === 0
  const totalKcal = day.meals.reduce((s, m) => s + m.calories_kcal, 0)
  const topSession = day.exercise_sessions[0]
  const completedMeals     = day.meals.filter(m => m.status === 'completed').length
  const completedExercises = day.exercise_sessions.filter(s => s.status === 'completed').length
  const allMealsDone     = day.meals.length > 0 && completedMeals === day.meals.length
  const allExerciseDone  = !isRest && completedExercises === day.exercise_sessions.length

  return (
    <div
      onClick={onSelect}
      className={`w-52 shrink-0 rounded-xl border cursor-pointer transition-all ${
        selected
          ? 'border-primary bg-primary/5 shadow-md'
          : 'border-border bg-card hover:border-primary/40 hover:shadow-sm'
      }`}
    >
      {/* Header */}
      <div className="p-3 border-b border-border">
        <div className="flex items-center justify-between mb-0.5">
          <div className="flex items-center gap-1.5">
            <p className="font-semibold text-sm">{day.day_name}</p>
            {(allMealsDone || allExerciseDone) && (
              <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-green-500/15">
                <Check className="h-2.5 w-2.5 text-green-600 dark:text-green-400" />
              </span>
            )}
          </div>
          <button
            onClick={e => { e.stopPropagation(); onRegen() }}
            disabled={regenDisabled}
            className="text-muted-foreground hover:text-primary transition-colors p-0.5 rounded"
            title="Regenerate this day"
          >
            {regenLoading
              ? <Loader2 className="h-3.5 w-3.5 animate-spin" />
              : <RefreshCw className="h-3.5 w-3.5" />}
          </button>
        </div>
        <p className="text-xs text-muted-foreground">{dayDate(weekStart, day.day_index)}</p>
      </div>

      <div className="p-3 space-y-2.5">
        {/* Rest / Active badge */}
        {isRest ? (
          <div className="flex items-center gap-1.5">
            <Moon className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="text-xs text-muted-foreground font-medium">Rest day</span>
          </div>
        ) : (
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5">
              <Activity className="h-3.5 w-3.5 text-primary" />
              <span className="text-xs font-medium text-primary">{day.exercise_sessions.length} session{day.exercise_sessions.length > 1 ? 's' : ''}</span>
            </div>
            {topSession && (
              <div className="space-y-1">
                <p className="text-xs font-medium truncate">{topSession.name}</p>
                <div className="flex gap-1 flex-wrap">
                  <span className={`text-[10px] px-1.5 py-0.5 rounded-full font-medium ${exerciseTypeColor(topSession.exercise_type)}`}>
                    {topSession.exercise_type}
                  </span>
                  <span className={`text-[10px] px-1.5 py-0.5 rounded-full font-medium ${intensityColor(topSession.intensity)}`}>
                    {topSession.intensity}
                  </span>
                </div>
                {topSession.pre_exercise_glucose_check && (
                  <div className="flex items-center gap-1 text-amber-600 dark:text-amber-400">
                    <Zap className="h-3 w-3" />
                    <span className="text-[10px] font-medium">Glucose check</span>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Divider */}
        <div className="border-t border-border" />

        {/* Meal summary */}
        <div className="flex items-center gap-1.5">
          <Apple className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="text-xs text-muted-foreground">{day.meals.length} meals</span>
        </div>
        {totalKcal > 0 && (
          <p className="text-xs font-semibold">{Math.round(totalKcal).toLocaleString()} kcal</p>
        )}

        {/* Expand cue */}
        <div className="flex items-center justify-end pt-0.5">
          <span className="text-[10px] text-muted-foreground flex items-center gap-0.5">
            Details <ChevronRight className="h-3 w-3" />
          </span>
        </div>
      </div>
    </div>
  )
}
