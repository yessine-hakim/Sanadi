import { MutationObserver, QueryClient, QueryObserver } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  generateWellnessPlan,
  getWellnessPlanById,
  regenerateWellnessDay,
  updateExerciseStatus,
  updateMealStatus,
  type WeeklyWellnessPlan,
} from '@/lib/wellness-api'
import { wellnessKeys } from './keys'
import { useFakeTimersAsClient } from './test-env'
import {
  applyItemStatus,
  currentPlanQueryOptions,
  describePlanOutcome,
  generatePlanOptions,
  isPlanPending,
  planQueryOptions,
  regenerateDayOptions,
  setItemStatusOptions,
} from './wellness'

vi.mock('@/lib/wellness-api', () => ({
  generateWellnessPlan: vi.fn(),
  getWellnessPlan: vi.fn(),
  getWellnessPlanById: vi.fn(),
  regenerateWellnessDay: vi.fn(),
  updateExerciseStatus: vi.fn(),
  updateMealStatus: vi.fn(),
}))

const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

function makePlan(overrides: Partial<WeeklyWellnessPlan> = {}): WeeklyWellnessPlan {
  return {
    id: 1,
    week_start: '2026-10-12',
    status: 'ready',
    generation_error: '',
    regenerating_day: null,
    fitness_level: 'beginner',
    goal: 'maintenance',
    cuisine: 'mediterranean',
    generated_at: null,
    week_summary: {},
    days: DAY_NAMES.map((day_name, day_index) => ({
      day_index,
      day_name,
      meals:
        day_index === 0
          ? [
              {
                id: 10,
                meal_type: 'breakfast',
                name: 'Oats',
                description: '',
                ingredients: [],
                preparation_time_minutes: 5,
                calories_kcal: 300,
                carbs_g: 40,
                protein_g: 10,
                fat_g: 5,
                sugar_g: 2,
                glycemic_index: 'low',
                glycemic_load: 'low',
                diabetes_rationale: '',
                status: 'planned',
              },
            ]
          : [],
      exercise_sessions:
        day_index === 0
          ? [
              {
                id: 20,
                exercise_type: 'cardio',
                name: 'Walk',
                description: '',
                intensity: 'low',
                duration_minutes: 30,
                sets: null,
                reps: null,
                equipment: [],
                pre_exercise_glucose_check: false,
                post_exercise_snack_tip: '',
                diabetes_rationale: '',
                status: 'planned',
              },
            ]
          : [],
    })),
    ...overrides,
  }
}

const newClient = () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } })

beforeEach(() => vi.resetAllMocks())

describe('isPlanPending', () => {
  it('is true while the plan is pending', () => expect(isPlanPending(makePlan({ status: 'pending' }))).toBe(true))
  it('is true while a day regenerates on a ready plan', () =>
    expect(isPlanPending(makePlan({ regenerating_day: 2 }))).toBe(true))
  it('is false for a settled ready plan', () => expect(isPlanPending(makePlan())).toBe(false))
  it('is false for a failed plan', () => expect(isPlanPending(makePlan({ status: 'failed' }))).toBe(false))
})

describe('applyItemStatus', () => {
  it('changes only the targeted meal and leaves the input untouched', () => {
    const plan = makePlan()
    const next = applyItemStatus(plan, 'meal', 10, 'completed')
    expect(next).not.toBe(plan)
    expect(next.days[0].meals[0].status).toBe('completed')
    expect(next.days[0].exercise_sessions[0].status).toBe('planned')
    expect(next.days[1]).toEqual(plan.days[1])
    expect(plan.days[0].meals[0].status).toBe('planned')
  })

  it('changes only the targeted exercise session', () => {
    const plan = makePlan()
    const next = applyItemStatus(plan, 'exercise', 20, 'skipped')
    expect(next.days[0].exercise_sessions[0].status).toBe('skipped')
    expect(next.days[0].meals[0].status).toBe('planned')
    expect(plan.days[0].exercise_sessions[0].status).toBe('planned')
  })

  it('ignores an id that belongs to the other kind', () => {
    const next = applyItemStatus(makePlan(), 'exercise', 10, 'completed')
    expect(next.days[0].meals[0].status).toBe('planned')
  })
})

describe('describePlanOutcome', () => {
  it('reports a failed generation with its error', () =>
    expect(
      describePlanOutcome({ kind: 'generate' }, makePlan({ status: 'failed', generation_error: 'LLM down' })),
    ).toEqual({ ok: false, message: 'Generation failed: LLM down' }))

  it('falls back to unknown error', () => {
    const out = describePlanOutcome({ kind: 'generate' }, makePlan({ status: 'failed', generation_error: '' }))
    expect(out.ok).toBe(false)
    expect(out.message).toContain('unknown error')
  })

  it('treats a ready plan carrying generation_error as a failure', () =>
    expect(describePlanOutcome({ kind: 'generate' }, makePlan({ generation_error: 'partial' }))).toEqual({
      ok: false,
      message: 'Generation failed: partial',
    }))

  it('reports a ready plan', () =>
    expect(describePlanOutcome({ kind: 'generate' }, makePlan())).toEqual({ ok: true, message: 'Wellness plan ready!' }))

  it('reports a failed day regeneration', () =>
    expect(describePlanOutcome({ kind: 'regenerate', dayIndex: 2 }, makePlan({ generation_error: 'nope' }))).toEqual({
      ok: false,
      message: 'Regeneration failed: nope',
    }))

  it('reports a regenerated day by name', () =>
    expect(describePlanOutcome({ kind: 'regenerate', dayIndex: 2 }, makePlan())).toEqual({
      ok: true,
      message: 'Wednesday regenerated',
    }))
})

describe('currentPlanQueryOptions', () => {
  it('keys on the patient', () => expect(currentPlanQueryOptions('p1').queryKey).toEqual(wellnessKeys.current('p1')))
})

describe('planQueryOptions', () => {
  useFakeTimersAsClient()

  function observe(client: QueryClient) {
    return new QueryObserver(client, planQueryOptions(client, 1, 'p1')).subscribe(() => {})
  }

  it('polls while pending, then stops and writes the ready plan to the current cache', async () => {
    const client = newClient()
    const ready = makePlan({ status: 'ready' })
    vi.mocked(getWellnessPlanById)
      .mockResolvedValueOnce(makePlan({ status: 'pending' }))
      .mockResolvedValue(ready)
    const unsubscribe = observe(client)
    await vi.advanceTimersByTimeAsync(0)
    expect(getWellnessPlanById).toHaveBeenCalledTimes(1)
    expect(client.getQueryData(wellnessKeys.current('p1'))).toBeUndefined()
    await vi.advanceTimersByTimeAsync(2000)
    expect(getWellnessPlanById).toHaveBeenCalledTimes(2)
    expect(client.getQueryData(wellnessKeys.current('p1'))).toEqual(ready)
    await vi.advanceTimersByTimeAsync(20_000)
    expect(getWellnessPlanById).toHaveBeenCalledTimes(2)
    unsubscribe()
  })

  it('keeps polling a ready plan that is regenerating a day, without writing it to the current cache', async () => {
    const client = newClient()
    vi.mocked(getWellnessPlanById).mockResolvedValue(makePlan({ status: 'ready', regenerating_day: 2 }))
    const unsubscribe = observe(client)
    try {
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(4000)
      expect(getWellnessPlanById).toHaveBeenCalledTimes(3)
      expect(client.getQueryData(wellnessKeys.current('p1'))).toBeUndefined()
    } finally {
      unsubscribe()
    }
  })

  it('does not write a failed plan to the current cache', async () => {
    const client = newClient()
    vi.mocked(getWellnessPlanById).mockResolvedValue(makePlan({ status: 'failed', generation_error: 'x' }))
    const unsubscribe = observe(client)
    await vi.advanceTimersByTimeAsync(5000)
    expect(getWellnessPlanById).toHaveBeenCalledTimes(1)
    expect(client.getQueryData(wellnessKeys.detail(1))).toMatchObject({ status: 'failed' })
    expect(client.getQueryData(wellnessKeys.current('p1'))).toBeUndefined()
    unsubscribe()
  })
})

describe('plan mutations', () => {
  it('generatePlanOptions seeds the detail key with the returned plan', async () => {
    const client = newClient()
    const pending = makePlan({ id: 7, status: 'pending' })
    vi.mocked(generateWellnessPlan).mockResolvedValue(pending)
    await new MutationObserver(client, generatePlanOptions(client)).mutate({ cuisine: 'maghreb' })
    expect(generateWellnessPlan).toHaveBeenCalledWith({ cuisine: 'maghreb' })
    expect(client.getQueryData(wellnessKeys.detail(7))).toEqual(pending)
  })

  it('seeding replaces earlier final data for a reused plan id', async () => {
    const client = newClient()
    client.setQueryData(wellnessKeys.detail(3), makePlan({ id: 3, status: 'ready' }))
    const regenerating = makePlan({ id: 3, regenerating_day: 2 })
    vi.mocked(regenerateWellnessDay).mockResolvedValue(regenerating)
    await new MutationObserver(client, regenerateDayOptions(client)).mutate({ planId: 3, dayIndex: 2 })
    expect(client.getQueryData(wellnessKeys.detail(3))).toEqual(regenerating)
  })

  it('regenerateDayOptions seeds the detail key with the returned plan', async () => {
    const client = newClient()
    const regenerating = makePlan({ id: 3, regenerating_day: 2 })
    vi.mocked(regenerateWellnessDay).mockResolvedValue(regenerating)
    await new MutationObserver(client, regenerateDayOptions(client)).mutate({ planId: 3, dayIndex: 2 })
    expect(regenerateWellnessDay).toHaveBeenCalledWith(3, 2)
    expect(client.getQueryData(wellnessKeys.detail(3))).toEqual(regenerating)
  })
})

describe('setItemStatusOptions', () => {
  const seed = (client: QueryClient) => {
    const plan = makePlan()
    client.setQueryData(wellnessKeys.current('p1'), plan)
    return plan
  }
  const cachedPlan = (client: QueryClient) => client.getQueryData<WeeklyWellnessPlan>(wellnessKeys.current('p1'))

  it('keeps the new status after the request succeeds', async () => {
    const client = newClient()
    seed(client)
    vi.mocked(updateMealStatus).mockResolvedValue({ id: 10, status: 'completed' })
    await new MutationObserver(client, setItemStatusOptions(client, 'p1')).mutate({
      kind: 'meal',
      id: 10,
      status: 'completed',
    })
    expect(updateMealStatus).toHaveBeenCalledWith(10, 'completed')
    expect(cachedPlan(client)?.days[0].meals[0].status).toBe('completed')
  })

  it('shows the new status optimistically while the request is in flight', async () => {
    const client = newClient()
    seed(client)
    let resolve!: (v: { id: number; status: 'skipped' }) => void
    vi.mocked(updateExerciseStatus).mockReturnValue(new Promise((r) => (resolve = r)))
    const done = new MutationObserver(client, setItemStatusOptions(client, 'p1')).mutate({
      kind: 'exercise',
      id: 20,
      status: 'skipped',
    })
    await vi.waitFor(() => expect(updateExerciseStatus).toHaveBeenCalled())
    expect(cachedPlan(client)?.days[0].exercise_sessions[0].status).toBe('skipped')
    resolve({ id: 20, status: 'skipped' })
    await done
  })

  it('restores the previous plan and rejects when the request fails', async () => {
    const client = newClient()
    const before = seed(client)
    let reject!: (e: Error) => void
    vi.mocked(updateMealStatus).mockReturnValue(new Promise((_, r) => (reject = r)))
    const done = new MutationObserver(client, setItemStatusOptions(client, 'p1')).mutate({
      kind: 'meal',
      id: 10,
      status: 'completed',
    })
    await vi.waitFor(() => expect(cachedPlan(client)?.days[0].meals[0].status).toBe('completed'))
    reject(new Error('500'))
    await expect(done).rejects.toThrow('500')
    expect(cachedPlan(client)).toEqual(before)
  })

  it('rolls back only the failed item and keeps a concurrent optimistic change to another item', async () => {
    const client = newClient()
    seed(client)
    let rejectMeal!: (e: Error) => void
    let resolveExercise!: (v: { id: number; status: 'skipped' }) => void
    vi.mocked(updateMealStatus).mockReturnValue(new Promise((_, r) => (rejectMeal = r)))
    vi.mocked(updateExerciseStatus).mockReturnValue(new Promise((r) => (resolveExercise = r)))
    const meal = new MutationObserver(client, setItemStatusOptions(client, 'p1')).mutate({
      kind: 'meal',
      id: 10,
      status: 'completed',
    })
    const exercise = new MutationObserver(client, setItemStatusOptions(client, 'p1')).mutate({
      kind: 'exercise',
      id: 20,
      status: 'skipped',
    })
    await vi.waitFor(() => {
      expect(cachedPlan(client)?.days[0].meals[0].status).toBe('completed')
      expect(cachedPlan(client)?.days[0].exercise_sessions[0].status).toBe('skipped')
    })
    rejectMeal(new Error('500'))
    await expect(meal).rejects.toThrow('500')
    expect(cachedPlan(client)?.days[0].meals[0].status).toBe('planned')
    expect(cachedPlan(client)?.days[0].exercise_sessions[0].status).toBe('skipped')
    resolveExercise({ id: 20, status: 'skipped' })
    await exercise
  })

  it('leaves a null current plan alone when the request fails', async () => {
    const client = newClient()
    client.setQueryData(wellnessKeys.current('p1'), null)
    vi.mocked(updateMealStatus).mockRejectedValue(new Error('500'))
    await expect(
      new MutationObserver(client, setItemStatusOptions(client, 'p1')).mutate({ kind: 'meal', id: 10, status: 'completed' }),
    ).rejects.toThrow('500')
    expect(client.getQueryData(wellnessKeys.current('p1'))).toBeNull()
  })
})
