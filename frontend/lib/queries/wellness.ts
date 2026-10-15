import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query'
import {
  generateWellnessPlan,
  getWellnessPlan,
  getWellnessPlanById,
  regenerateWellnessDay,
  updateExerciseStatus,
  updateMealStatus,
  type GenerateWellnessPlanOptions,
  type ItemStatus,
  type WeeklyWellnessPlan,
} from '@/lib/wellness-api'
import { wellnessKeys } from './keys'
import { pollWhile } from './polling'

export const isPlanPending = (plan: WeeklyWellnessPlan) =>
  plan.status === 'pending' || plan.regenerating_day !== null

export function applyItemStatus(
  plan: WeeklyWellnessPlan,
  kind: 'meal' | 'exercise',
  id: number,
  status: ItemStatus,
): WeeklyWellnessPlan {
  return {
    ...plan,
    days: plan.days.map((day) => ({
      ...day,
      meals: kind === 'meal' ? day.meals.map((m) => (m.id === id ? { ...m, status } : m)) : day.meals,
      exercise_sessions:
        kind === 'exercise'
          ? day.exercise_sessions.map((s) => (s.id === id ? { ...s, status } : s))
          : day.exercise_sessions,
    })),
  }
}

export type PlanJob = { kind: 'generate' } | { kind: 'regenerate'; dayIndex: number }

export function describePlanOutcome(job: PlanJob, plan: WeeklyWellnessPlan): { ok: boolean; message: string } {
  if (job.kind === 'generate') {
    if (plan.status === 'failed') {
      return { ok: false, message: 'Generation failed: ' + (plan.generation_error || 'unknown error') }
    }
    // A failed regeneration over an existing plan leaves that plan ready with the error attached.
    if (plan.generation_error) return { ok: false, message: 'Generation failed: ' + plan.generation_error }
    return { ok: true, message: 'Wellness plan ready!' }
  }
  if (plan.generation_error) return { ok: false, message: 'Regeneration failed: ' + plan.generation_error }
  return { ok: true, message: `${plan.days[job.dayIndex]?.day_name} regenerated` }
}

export const currentPlanQueryOptions = (patientId: string) => ({
  queryKey: wellnessKeys.current(patientId),
  queryFn: () => getWellnessPlan(patientId),
})

export function planQueryOptions(client: QueryClient, id: number, patientId: string | undefined) {
  return {
    queryKey: wellnessKeys.detail(id),
    queryFn: async () => {
      const plan = await getWellnessPlanById(id)
      // The screen reads the plan from the current-plan cache, so a finished plan is written there.
      if (patientId && plan.status === 'ready' && !isPlanPending(plan)) {
        client.setQueryData(wellnessKeys.current(patientId), plan)
      }
      return plan
    },
    refetchInterval: pollWhile<WeeklyWellnessPlan>(isPlanPending),
  }
}

export const generatePlanOptions = (client: QueryClient) => ({
  mutationFn: (opts: GenerateWellnessPlanOptions) => generateWellnessPlan(opts),
  // The 202 body is the pending plan: seed it so polling starts from real data.
  onSuccess: (plan: WeeklyWellnessPlan) => {
    client.setQueryData(wellnessKeys.detail(plan.id), plan)
  },
})

export const regenerateDayOptions = (client: QueryClient) => ({
  mutationFn: (v: { planId: number; dayIndex: number }) => regenerateWellnessDay(v.planId, v.dayIndex),
  onSuccess: (plan: WeeklyWellnessPlan) => {
    client.setQueryData(wellnessKeys.detail(plan.id), plan)
  },
})

export type ItemStatusVars = { kind: 'meal' | 'exercise'; id: number; status: ItemStatus }

export const setItemStatusOptions = (client: QueryClient, patientId: string) => ({
  mutationFn: (v: ItemStatusVars) =>
    v.kind === 'meal' ? updateMealStatus(v.id, v.status) : updateExerciseStatus(v.id, v.status),
  onMutate: async (v: ItemStatusVars) => {
    const key = wellnessKeys.current(patientId)
    await client.cancelQueries({ queryKey: key })
    const previous = client.getQueryData<WeeklyWellnessPlan | null>(key)
    if (previous) client.setQueryData(key, applyItemStatus(previous, v.kind, v.id, v.status))
    return { previous }
  },
  onError: (
    _error: Error,
    _v: ItemStatusVars,
    context: { previous: WeeklyWellnessPlan | null | undefined } | undefined,
  ) => {
    client.setQueryData(wellnessKeys.current(patientId), context?.previous)
  },
})

export function useCurrentWellnessPlan(patientId: string | undefined) {
  return useQuery({ ...currentPlanQueryOptions(patientId ?? ''), enabled: Boolean(patientId) })
}

export function useWellnessPlan(id: number | null, patientId: string | undefined) {
  const client = useQueryClient()
  return useQuery({ ...planQueryOptions(client, id ?? -1, patientId), enabled: id !== null })
}

export function useGeneratePlan() {
  return useMutation(generatePlanOptions(useQueryClient()))
}

export function useRegenerateDay() {
  return useMutation(regenerateDayOptions(useQueryClient()))
}

export function useSetItemStatus(patientId: string | undefined) {
  return useMutation(setItemStatusOptions(useQueryClient(), patientId ?? ''))
}
