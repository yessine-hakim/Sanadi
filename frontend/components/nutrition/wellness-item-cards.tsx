'use client'

import { useState } from 'react'
import { Check, ChevronDown, Clock, Flame, SkipForward, Undo2, Zap } from 'lucide-react'
import { toast } from 'sonner'

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { MealPhoto } from '@/components/nutrition/meal-photo'
import { ExerciseGif, SetTracker } from '@/components/nutrition/exercise-visual'
import type { ItemStatus, WellnessExerciseSession, WellnessMealItem } from '@/lib/wellness-api'
import { exerciseTypeColor, giColor, intensityColor, mealTypeColor, mealTypeLabel } from './wellness-style'

function CompletionToggle({
  status, onComplete, onSkip, onUndo,
}: {
  status: ItemStatus
  onComplete: () => void
  onSkip: () => void
  onUndo: () => void
}) {
  if (status === 'completed') {
    return (
      <button
        onClick={onUndo}
        className="flex items-center gap-1.5 rounded-full bg-green-500/15 border border-green-500/30 text-green-700 dark:text-green-400 px-2.5 py-1 text-xs font-semibold hover:bg-green-500/25 transition-colors"
        title="Mark as planned"
      >
        <Check className="h-3.5 w-3.5" />
        Done
      </button>
    )
  }
  if (status === 'skipped') {
    return (
      <button
        onClick={onUndo}
        className="flex items-center gap-1.5 rounded-full bg-muted border border-border text-muted-foreground px-2.5 py-1 text-xs font-semibold hover:bg-muted/70 transition-colors"
        title="Mark as planned"
      >
        <Undo2 className="h-3.5 w-3.5" />
        Skipped
      </button>
    )
  }
  return (
    <div className="flex gap-1.5">
      <button
        onClick={onComplete}
        className="flex items-center gap-1 rounded-full border border-border text-muted-foreground px-2.5 py-1 text-xs font-medium hover:bg-green-500/10 hover:border-green-500/30 hover:text-green-700 dark:hover:text-green-400 transition-colors"
        title="Mark as completed"
      >
        <Check className="h-3.5 w-3.5" />
        Done
      </button>
      <button
        onClick={onSkip}
        className="flex items-center gap-1 rounded-full border border-border text-muted-foreground px-2 py-1 text-xs font-medium hover:bg-muted transition-colors"
        title="Mark as skipped"
      >
        <SkipForward className="h-3.5 w-3.5" />
      </button>
    </div>
  )
}

// ── Exercise session card ──────────────────────────────────────────────────────

export function SessionCard({
  s,
  onStatusChange,
}: {
  s: WellnessExerciseSession
  onStatusChange: (id: number, status: ItemStatus) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)

  const changeStatus = async (next: ItemStatus) => {
    if (!s.id || saving) return
    setSaving(true)
    try {
      await onStatusChange(s.id, next)
    } catch {
      toast.error('Could not save — try again')
    } finally {
      setSaving(false)
    }
  }

  const isSkipped   = s.status === 'skipped'
  const isCompleted = s.status === 'completed'

  return (
    <div className={`rounded-lg border bg-card p-4 space-y-3 transition-colors ${
      isCompleted ? 'border-green-500/40 bg-green-500/5' :
      isSkipped   ? 'border-border opacity-60' : 'border-border'
    }`}>
      {/* Animated exercise GIF + how-to steps */}
      <ExerciseGif name={s.name} exerciseType={s.exercise_type} />

      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="space-y-1">
          <p className={`font-medium text-sm ${isSkipped ? 'line-through text-muted-foreground' : ''}`}>{s.name}</p>
          <p className="text-xs text-muted-foreground">{s.description}</p>
        </div>
        <span className={`text-[10px] px-2 py-0.5 rounded-full font-semibold shrink-0 ${exerciseTypeColor(s.exercise_type)}`}>
          {s.exercise_type}
        </span>
      </div>

      {/* Duration + intensity */}
      <div className="flex flex-wrap gap-3 text-xs text-muted-foreground">
        <span className="flex items-center gap-1"><Clock className="h-3.5 w-3.5" />{s.duration_minutes} min</span>
        <span className={`flex items-center gap-1 font-medium ${intensityColor(s.intensity)} px-1.5 py-0.5 rounded-full`}>
          <Flame className="h-3 w-3" />{s.intensity}
        </span>
      </div>

      {/* Interactive set tracker */}
      {s.sets && s.sets > 0 && (
        <SetTracker sets={s.sets} reps={s.reps} />
      )}

      {/* Equipment */}
      {s.equipment?.length > 0 && (
        <div className="flex gap-1 flex-wrap">
          {s.equipment.map(e => (
            <span key={e} className="text-[10px] bg-muted text-muted-foreground px-2 py-0.5 rounded-full">{e}</span>
          ))}
        </div>
      )}

      {/* Glucose check warning */}
      {s.pre_exercise_glucose_check && (
        <div className="flex items-center gap-2 rounded-md bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 px-3 py-2">
          <Zap className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0" />
          <p className="text-xs text-amber-700 dark:text-amber-300 font-medium">Check glucose before starting</p>
        </div>
      )}

      {/* Post-workout snack tip */}
      {s.post_exercise_snack_tip && (
        <p className="text-xs text-muted-foreground border-l-2 border-primary/40 pl-2">{s.post_exercise_snack_tip}</p>
      )}

      {/* Diabetes rationale */}
      {s.diabetes_rationale && (
        <Collapsible open={open} onOpenChange={setOpen}>
          <CollapsibleTrigger className="flex items-center gap-1 text-xs text-primary hover:underline">
            Why this session <ChevronDown className={`h-3 w-3 transition-transform ${open ? 'rotate-180' : ''}`} />
          </CollapsibleTrigger>
          <CollapsibleContent>
            <p className="text-xs text-muted-foreground mt-1.5 leading-relaxed">{s.diabetes_rationale}</p>
          </CollapsibleContent>
        </Collapsible>
      )}

      {/* Completion toggle */}
      <div className={`flex items-center justify-between pt-1 border-t border-border ${saving ? 'opacity-50 pointer-events-none' : ''}`}>
        <span className="text-[11px] text-muted-foreground">Did you complete this session?</span>
        <CompletionToggle
          status={s.status}
          onComplete={() => changeStatus('completed')}
          onSkip={() => changeStatus('skipped')}
          onUndo={() => changeStatus('planned')}
        />
      </div>
    </div>
  )
}

// ── Meal card ─────────────────────────────────────────────────────────────────

export function MealCard({
  m,
  onStatusChange,
}: {
  m: WellnessMealItem
  onStatusChange: (id: number, status: ItemStatus) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const totalMacros = m.carbs_g + m.protein_g + m.fat_g || 1

  const changeStatus = async (next: ItemStatus) => {
    if (!m.id || saving) return
    setSaving(true)
    try {
      await onStatusChange(m.id, next)
    } catch {
      toast.error('Could not save — try again')
    } finally {
      setSaving(false)
    }
  }

  const isSkipped   = m.status === 'skipped'
  const isCompleted = m.status === 'completed'

  return (
    <div className={`rounded-lg border bg-card p-3 space-y-3 min-w-0 overflow-hidden transition-colors ${
      isCompleted ? 'border-green-500/40 bg-green-500/5' :
      isSkipped   ? 'border-border opacity-60' : 'border-border'
    }`}>
      <MealPhoto name={m.name} />

      <div className="flex items-start justify-between gap-2">
        <div className="space-y-0.5 min-w-0">
          <p className={`font-medium text-sm ${isSkipped ? 'line-through text-muted-foreground' : ''}`}>{m.name}</p>
          <p className="text-xs text-muted-foreground">{m.description}</p>
        </div>
        <span className={`text-[10px] px-2 py-0.5 rounded-full font-semibold shrink-0 ${mealTypeColor(m.meal_type)}`}>
          {mealTypeLabel(m.meal_type)}
        </span>
      </div>

      {/* Macro bar */}
      <div className="space-y-1.5">
        <div className="flex justify-between text-xs">
          <span className="text-muted-foreground">{Math.round(m.calories_kcal)} kcal</span>
          <span className={`font-medium ${giColor(m.glycemic_index)}`}>GI {m.glycemic_index}</span>
        </div>
        <div className="flex h-1.5 rounded-full overflow-hidden gap-px">
          <div className="bg-amber-400" style={{ width: `${(m.carbs_g / totalMacros) * 100}%` }} />
          <div className="bg-blue-400"  style={{ width: `${(m.protein_g / totalMacros) * 100}%` }} />
          <div className="bg-rose-400"  style={{ width: `${(m.fat_g / totalMacros) * 100}%` }} />
        </div>
        <div className="flex gap-3 text-[10px] text-muted-foreground">
          <span className="flex items-center gap-1"><span className="inline-block w-2 h-2 rounded-sm bg-amber-400" />C {Math.round(m.carbs_g)}g</span>
          <span className="flex items-center gap-1"><span className="inline-block w-2 h-2 rounded-sm bg-blue-400"  />P {Math.round(m.protein_g)}g</span>
          <span className="flex items-center gap-1"><span className="inline-block w-2 h-2 rounded-sm bg-rose-400"  />F {Math.round(m.fat_g)}g</span>
        </div>
      </div>

      <Collapsible open={open} onOpenChange={setOpen}>
        <CollapsibleTrigger className="flex items-center gap-1 text-xs text-primary hover:underline">
          Ingredients & rationale <ChevronDown className={`h-3 w-3 transition-transform ${open ? 'rotate-180' : ''}`} />
        </CollapsibleTrigger>
        <CollapsibleContent className="space-y-2 mt-2">
          <div className="flex flex-wrap gap-1">
            {m.ingredients.map((ing, i) => (
              <span key={i} className="text-[10px] bg-muted px-2 py-0.5 rounded-full text-muted-foreground">{ing}</span>
            ))}
          </div>
          {m.diabetes_rationale && (
            <p className="text-xs text-muted-foreground border-l-2 border-primary/40 pl-2 leading-relaxed">
              {m.diabetes_rationale}
            </p>
          )}
        </CollapsibleContent>
      </Collapsible>

      {/* Completion toggle */}
      <div className={`flex items-center justify-between pt-1 border-t border-border ${saving ? 'opacity-50 pointer-events-none' : ''}`}>
        <span className="text-[11px] text-muted-foreground">Did you eat this?</span>
        <CompletionToggle
          status={m.status}
          onComplete={() => changeStatus('completed')}
          onSkip={() => changeStatus('skipped')}
          onUndo={() => changeStatus('planned')}
        />
      </div>
    </div>
  )
}
