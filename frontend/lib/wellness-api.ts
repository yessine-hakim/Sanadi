import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

type Schemas = components['schemas']

// ── Types ─────────────────────────────────────────────────────────────────────

export type GILevel         = Schemas['GlycemicLevelEnum']
export type Intensity       = Schemas['IntensityEnum']
export type MealType        = Schemas['MealTypeEnum']
export type ItemStatus      = Schemas['ItemStatusEnum']
// The schema types exercise_type as a free string.
export type ExerciseType    = 'cardio' | 'strength' | 'flexibility' | 'HIIT' | 'mobility'
// Request-side hints: the schema types these as plain strings.
export type FitnessLevel    = 'beginner' | 'intermediate' | 'advanced'
export type FitnessGoal     = 'weight_loss' | 'muscle_gain' | 'endurance' | 'flexibility' | 'maintenance'
export type CuisineOption   = 'mediterranean' | 'maghreb' | 'middle_eastern' | 'western'

export type WellnessExerciseSession = Schemas['WellnessExerciseSession']
export type WellnessMealItem        = Schemas['WellnessMeal']
export type WellnessDay             = Schemas['WellnessDay']
export type WellnessWeekSummary     = Schemas['WellnessWeekSummary']
export type WeeklyWellnessPlan      = Schemas['WellnessPlan']

export interface GenerateWellnessPlanOptions {
  cuisine?: CuisineOption
  fitness_level?: FitnessLevel
  goal?: FitnessGoal
  sessions_per_week?: number
  minutes_per_session?: number
  available_equipment?: string[]
  injuries_or_limits?: string[]
}

// ── API functions ─────────────────────────────────────────────────────────────

export const generateWellnessPlan = (options: GenerateWellnessPlanOptions = {}) =>
  unwrap(djangoApi.POST('/api/v1/nutrition/wellness-plan/generate', { body: options }))

// Any failure (404 when no plan exists yet, network, auth) resolves null.
export async function getWellnessPlan(patientId?: string): Promise<WeeklyWellnessPlan | null> {
  try {
    return await unwrap(
      djangoApi.GET('/api/v1/nutrition/wellness-plan/current', {
        params: { query: { patient_id: patientId || undefined } },
      }),
    )
  } catch {
    return null
  }
}

export const getWellnessPlanById = (planId: number) =>
  unwrap(djangoApi.GET('/api/v1/nutrition/wellness-plan/{id}', { params: { path: { id: planId } } }))

export const regenerateWellnessDay = (planId: number, dayIndex: number) =>
  unwrap(
    djangoApi.POST('/api/v1/nutrition/wellness-plan/{id}/regenerate-day', {
      params: { path: { id: planId } },
      body: { day_index: dayIndex },
    }),
  )

export const updateExerciseStatus = (sessionId: number, status: ItemStatus) =>
  unwrap(
    djangoApi.PATCH('/api/v1/nutrition/exercise/{id}/status', {
      params: { path: { id: sessionId } },
      body: { status },
    }),
  )

export const updateMealStatus = (mealId: number, status: ItemStatus) =>
  unwrap(
    djangoApi.PATCH('/api/v1/nutrition/meal/{id}/status', {
      params: { path: { id: mealId } },
      body: { status },
    }),
  )
