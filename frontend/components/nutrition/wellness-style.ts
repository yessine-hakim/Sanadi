// Colour and label helpers shared by the wellness planner cards.
import { addDays, format, parseISO } from 'date-fns'

export const dayDate = (weekStart: string, idx: number) =>
  format(addDays(parseISO(weekStart), idx), 'MMM d')

export const intensityColor = (i: string) =>
  i === 'high'     ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
  : i === 'moderate' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400'
  : 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400'

export const exerciseTypeColor = (t: string) => {
  const m: Record<string, string> = {
    cardio:      'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400',
    strength:    'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400',
    HIIT:        'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400',
    flexibility: 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400',
    mobility:    'bg-teal-100 text-teal-700 dark:bg-teal-900/30 dark:text-teal-400',
  }
  return m[t] ?? 'bg-muted text-muted-foreground'
}

export const mealTypeColor = (t: string) => {
  const m: Record<string, string> = {
    breakfast:           'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400',
    lunch:               'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400',
    dinner:              'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-400',
    snack:               'bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-400',
    pre_workout_snack:   'bg-sky-100 text-sky-700 dark:bg-sky-900/30 dark:text-sky-400',
    post_workout_snack:  'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400',
  }
  return m[t] ?? 'bg-muted text-muted-foreground'
}

export const mealTypeLabel = (t: string) =>
  t === 'pre_workout_snack'  ? 'Pre-Workout' :
  t === 'post_workout_snack' ? 'Post-Workout' :
  t.charAt(0).toUpperCase() + t.slice(1)

export const giColor = (g: string) =>
  g === 'low' ? 'text-green-600 dark:text-green-400' :
  g === 'medium' ? 'text-amber-600 dark:text-amber-400' :
  'text-red-600 dark:text-red-400'
