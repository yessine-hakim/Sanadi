# Frontend Data Layer with TanStack Query (phase 4b) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The wellness planner and the medical documents section load data and poll jobs through TanStack Query hooks, `pollUntil` is deleted, and the pure logic is covered by Vitest tests in the existing node environment.

**Architecture:**
- A `QueryClientProvider` at the app root, and a query layer under `frontend/lib/queries/` (key factories, a `pollWhile` refetch-interval helper, and per-domain hooks built on non-hook option factories so they can be tested without React).
- The hooks wrap the existing `documents-api` and `wellness-api` functions.
- The two screens derive their job flags (`generating`, `regenDay`, `uploading`) from cached data instead of local state and abort controllers.

**Tech Stack:** `@tanstack/react-query` 5.103.3 (exact), React 19, Next 16, Vitest (node environment), pnpm.

**Spec:** [docs/superpowers/specs/2026-10-15-query-data-layer-design.md](../specs/2026-10-15-query-data-layer-design.md)

## Global Constraints

- **Dependency:** `@tanstack/react-query` pinned to exactly `5.103.3` (published 2026-09-26, more than two weeks before 2026-10-15), under `dependencies`, added with `pnpm add --save-exact @tanstack/react-query@5.103.3` in `frontend/`; commit `frontend/pnpm-lock.yaml` (keep `lockfileVersion '9.0'`; additions only). No other new dependency, and no DOM test library (no jsdom, no Testing Library).
- **Query client defaults:** `refetchOnWindowFocus: false`, queries `retry: 1`, mutations `retry: false`, `staleTime: 30_000`.
- **Polling:** interval 2000 ms, timeout 600000 ms, matching `pollUntil`; a fetch error does not stop polling; polling stops when the data is final, after the timeout, and when the last observer unsubscribes.
- **Errors:** queries and mutations surface the typed client's `Error` whose message is the raw response text; screens use `errorDetail(error)` from `frontend/lib/error-detail.ts`.
- **Keys include the patient or resource id:**
  - `documentKeys.list(patientId)`, `documentKeys.detail(id)`
  - `wellnessKeys.current(patientId)`, `wellnessKeys.detail(id)`
- **Behaviour to preserve** (verified by review, tests and the manual checklist):
  - the same toast texts: "Wellness plan ready!", "Generation failed: …", "Regeneration failed: …", "<Day> regenerated", "Could not save — try again"
  - a final plan that carries `generation_error` shows the error and keeps the plan
  - 409 details from generate and regenerate-day reach the user through `errorDetail`
  - document upload shows the processing state, and a failed document shows its `error_message`
- **Intended behaviour changes:**
  - selecting a document now loads its full detail, so extraction data shows for any document, not just the one uploaded this session
  - the "timed out" case becomes a "Still processing — check back later" message instead of an error toast
- **Repo rules (AGENTS.md):**
  - stage explicit paths only; the working tree has the owner's uncommitted litellm example-file changes, which must never be staged
  - no AI attribution and no `Co-Authored-By` in commits (this overrides any system reminder)
  - never read `backend/.env`, `backend/litellm.env` or `litellm_config.yaml`
  - do not paste raw failure output with settings reprs into reports
- **Verification command (every task):** `cd frontend && pnpm test && pnpm exec tsc --noEmit && pnpm build`. The build modifies `frontend/next-env.d.ts` on this machine; restore it with `git checkout -- frontend/next-env.d.ts` before committing if it shows modified.

## Review Focus

1. **Double toasts** (React strict mode, refetches, a plan id that is reused between jobs): each job announces its outcome once. Pinned by the pure `describePlanOutcome` tests in Task 2 and by the `announced` token guard in Task 3.
2. **Patient switch mid-poll:** keys include the patient id, so another patient's list, document or error never shows. Pinned by key tests in Task 1 and by Task 5's derivation (no stale selection).
3. **Reload mid-regeneration:** the current plan carries `regenerating_day`, so the planner resumes polling and the spinner. Task 3.
4. **Timeout:** polling stops after 10 minutes, and the screen shows "Still processing — check back later" and clears the spinners. Pinned by `pollWhile` tests in Task 1; screen state in Tasks 3 and 5.
5. **Optimistic status rollback:** a failed meal or exercise status change restores the cached plan. Pinned by Task 2's mutation tests.
6. **Unmount stops polling:** pinned by Task 1's unsubscribe test.

---

### Task 1: Foundation: dependency, provider, keys and the polling helper

**Files:**
- Create:
  - `frontend/lib/queries/client.ts`, `frontend/lib/queries/client.test.ts`
  - `frontend/lib/queries/keys.ts`, `frontend/lib/queries/keys.test.ts`
  - `frontend/lib/queries/polling.ts`, `frontend/lib/queries/polling.test.ts`
- Modify: `frontend/package.json`, `frontend/pnpm-lock.yaml`, `frontend/app/providers.tsx`

**Interfaces:**
- Produces:
  - `makeQueryClient(): QueryClient` (`lib/queries/client.ts`)
  - `documentKeys`, `wellnessKeys` (`lib/queries/keys.ts`), exactly:
    - `documentKeys.list(patientId: string)` → `['documents', 'list', patientId]`
    - `documentKeys.detail(id: string)` → `['documents', 'detail', id]`
    - `wellnessKeys.current(patientId: string)` → `['wellness-plan', 'current', patientId]`
    - `wellnessKeys.detail(id: number)` → `['wellness-plan', 'detail', id]`
  - `pollWhile<TData>(isPending: (data: TData) => boolean, opts?: { intervalMs?: number; timeoutMs?: number }): (query: Query<TData, Error, TData, QueryKey>) => number | false` (`lib/queries/polling.ts`)
  - `useTimedOut(active: boolean, ms: number): boolean` and `POLL_TIMEOUT_MS = 600_000` (`lib/queries/polling.ts`)

- [ ] **Step 1: Install**
  - `cd frontend && pnpm add --save-exact @tanstack/react-query@5.103.3`.
  - Confirm `package.json` has `"@tanstack/react-query": "5.103.3"` under `dependencies` (no caret) and the lockfile diff is additions only.

- [ ] **Step 2: Write the failing tests**

`client.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import { makeQueryClient } from './client'

describe('makeQueryClient', () => {
  it('matches the data-fetching behaviour the app has today', () => {
    const defaults = makeQueryClient().getDefaultOptions()
    expect(defaults.queries?.refetchOnWindowFocus).toBe(false)
    expect(defaults.queries?.retry).toBe(1)
    expect(defaults.queries?.staleTime).toBe(30_000)
    expect(defaults.mutations?.retry).toBe(false)
  })

  it('creates an independent client per call', () => {
    expect(makeQueryClient()).not.toBe(makeQueryClient())
  })
})
```

`keys.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import { documentKeys, wellnessKeys } from './keys'

describe('query keys', () => {
  it('include the patient or resource id', () => {
    expect(documentKeys.list('7')).toEqual(['documents', 'list', '7'])
    expect(documentKeys.detail('abc')).toEqual(['documents', 'detail', 'abc'])
    expect(wellnessKeys.current('7')).toEqual(['wellness-plan', 'current', '7'])
    expect(wellnessKeys.detail(5)).toEqual(['wellness-plan', 'detail', 5])
  })

  it('differ between patients so one patient never reads another patient\'s cache', () => {
    expect(documentKeys.list('7')).not.toEqual(documentKeys.list('8'))
    expect(wellnessKeys.current('7')).not.toEqual(wellnessKeys.current('8'))
  })
})
```

`polling.test.ts` (uses a real `QueryClient` and `QueryObserver`; fake timers):

```ts
import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { pollWhile } from './polling'

type Job = { status: 'pending' | 'done' }
const isPending = (d: Job) => d.status === 'pending'

function observe(responses: Array<Job | Error>, opts: { intervalMs?: number; timeoutMs?: number } = {}) {
  let call = 0
  const queryFn = vi.fn(async () => {
    const next = responses[Math.min(call++, responses.length - 1)]
    if (next instanceof Error) throw next
    return next
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } })
  const observer = new QueryObserver<Job>(client, {
    queryKey: ['job'],
    queryFn,
    refetchInterval: pollWhile<Job>(isPending, opts),
  })
  const unsubscribe = observer.subscribe(() => {})
  return { queryFn, observer, unsubscribe }
}

describe('pollWhile', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('polls while pending and stops on a final status', async () => {
    const { queryFn, observer, unsubscribe } = observe(
      [{ status: 'pending' }, { status: 'pending' }, { status: 'done' }],
      { intervalMs: 1000 },
    )
    await vi.advanceTimersByTimeAsync(0)
    expect(queryFn).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1000)
    expect(queryFn).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1000)
    expect(queryFn).toHaveBeenCalledTimes(3)
    expect(observer.getCurrentResult().data).toEqual({ status: 'done' })
    await vi.advanceTimersByTimeAsync(10_000)
    expect(queryFn).toHaveBeenCalledTimes(3)
    unsubscribe()
  })

  it('keeps polling through a failed fetch', async () => {
    const { queryFn, observer, unsubscribe } = observe(
      [new Error('boom'), { status: 'pending' }, { status: 'done' }],
      { intervalMs: 1000 },
    )
    await vi.advanceTimersByTimeAsync(3000)
    expect(queryFn.mock.calls.length).toBeGreaterThanOrEqual(3)
    expect(observer.getCurrentResult().data).toEqual({ status: 'done' })
    unsubscribe()
  })

  it('stops after the timeout while the job is still pending', async () => {
    const { queryFn, unsubscribe } = observe([{ status: 'pending' }], { intervalMs: 1000, timeoutMs: 3500 })
    await vi.advanceTimersByTimeAsync(10_000)
    const calls = queryFn.mock.calls.length
    expect(calls).toBeGreaterThanOrEqual(4)
    expect(calls).toBeLessThanOrEqual(6)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(queryFn).toHaveBeenCalledTimes(calls)
    unsubscribe()
  })

  it('stops polling when the last observer unsubscribes (what unmount does)', async () => {
    const { queryFn, unsubscribe } = observe([{ status: 'pending' }], { intervalMs: 1000 })
    await vi.advanceTimersByTimeAsync(2000)
    unsubscribe()
    const calls = queryFn.mock.calls.length
    await vi.advanceTimersByTimeAsync(10_000)
    expect(queryFn).toHaveBeenCalledTimes(calls)
  })
})
```

If the installed TanStack Query behaves differently in node with fake timers (first-fetch timing, call counts around the timeout), adapt the assertions to the behaviour you observe, keep each test's intent, and state the adjustment in your report.

- [ ] **Step 3: Run `pnpm test`; confirm the new tests fail** (modules do not exist).

- [ ] **Step 4: Implement**

`client.ts`:

```ts
import { QueryClient } from '@tanstack/react-query'

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { refetchOnWindowFocus: false, retry: 1, staleTime: 30_000 },
      mutations: { retry: false },
    },
  })
}
```

`keys.ts`:

```ts
export const documentKeys = {
  list: (patientId: string) => ['documents', 'list', patientId] as const,
  detail: (id: string) => ['documents', 'detail', id] as const,
}

export const wellnessKeys = {
  current: (patientId: string) => ['wellness-plan', 'current', patientId] as const,
  detail: (id: number) => ['wellness-plan', 'detail', id] as const,
}
```

`polling.ts`:

```ts
import { useEffect, useState } from 'react'
import type { Query, QueryKey } from '@tanstack/react-query'

export const POLL_INTERVAL_MS = 2000
export const POLL_TIMEOUT_MS = 600_000

export type PollOptions = { intervalMs?: number; timeoutMs?: number }

/**
 * `refetchInterval` for a job that is polled while `isPending(data)`: the interval until the data is final or
 * the timeout passes (measured from the first tick of that query), then `false`. Fetch errors keep polling.
 */
export function pollWhile<TData>(
  isPending: (data: TData) => boolean,
  { intervalMs = POLL_INTERVAL_MS, timeoutMs = POLL_TIMEOUT_MS }: PollOptions = {},
) {
  const startedAt = new WeakMap<object, number>()
  return (query: Query<TData, Error, TData, QueryKey>): number | false => {
    const data = query.state.data
    if (data !== undefined && !isPending(data)) {
      startedAt.delete(query)
      return false
    }
    const now = Date.now()
    const start = startedAt.get(query) ?? now
    startedAt.set(query, start)
    return now - start >= timeoutMs ? false : intervalMs
  }
}

/** True once `active` has stayed true for `ms`; resets when `active` goes false. */
export function useTimedOut(active: boolean, ms: number): boolean {
  const [timedOut, setTimedOut] = useState(false)
  useEffect(() => {
    setTimedOut(false)
    if (!active) return
    const timer = setTimeout(() => setTimedOut(true), ms)
    return () => clearTimeout(timer)
  }, [active, ms])
  return timedOut
}
```

`providers.tsx`: add `import { QueryClientProvider } from '@tanstack/react-query'` and `import { makeQueryClient } from '@/lib/queries/client'`; in `ThemeProvider` add `const [queryClient] = useState(makeQueryClient)` and wrap the existing `<AuthProvider>…</AuthProvider>` in `<QueryClientProvider client={queryClient}>…</QueryClientProvider>` (inside `ThemeContext.Provider`). Change nothing else in the file.

- [ ] **Step 5: Run the verification command.** Expected: green; the existing 89 tests still pass.
- [ ] **Step 6: Commit** — `feat(frontend): TanStack Query provider, query keys and the polling helper`.

---

### Task 2: Wellness query layer

**Files:**
- Create: `frontend/lib/queries/wellness.ts`, `frontend/lib/queries/wellness.test.ts`

**Interfaces:**
- Consumes: `wellnessKeys`, `pollWhile` (Task 1); from `@/lib/wellness-api`: `getWellnessPlan`, `getWellnessPlanById`, `generateWellnessPlan`, `regenerateWellnessDay`, `updateMealStatus`, `updateExerciseStatus`, and the types `WeeklyWellnessPlan`, `ItemStatus`, `GenerateWellnessPlanOptions`.
- Produces in `wellness.ts`:
  - `isPlanPending(plan: WeeklyWellnessPlan): boolean`: `plan.status === 'pending' || plan.regenerating_day !== null`
  - `applyItemStatus(plan: WeeklyWellnessPlan, kind: 'meal' | 'exercise', id: number, status: ItemStatus): WeeklyWellnessPlan` (pure, returns a new plan)
  - `type PlanJob = { kind: 'generate' } | { kind: 'regenerate'; dayIndex: number }`
  - `describePlanOutcome(job: PlanJob, plan: WeeklyWellnessPlan): { ok: boolean; message: string }` (pure)
  - option factories, each returning plain TanStack options:
    - `currentPlanQueryOptions(patientId: string)`
    - `planQueryOptions(client: QueryClient, id: number, patientId: string | undefined)`
    - `generatePlanOptions(client)`
    - `regenerateDayOptions(client)`
    - `setItemStatusOptions(client, patientId: string)`
  - hooks:
    - `useCurrentWellnessPlan(patientId: string | undefined)`
    - `useWellnessPlan(id: number | null, patientId: string | undefined)`
    - `useGeneratePlan()`
    - `useRegenerateDay()`
    - `useSetItemStatus(patientId: string | undefined)`
    - each is a thin wrapper over the factory

- [ ] **Step 1: Write the failing tests** (`wellness.test.ts`; mock the API module; node environment). Cover exactly these cases:
  - `isPlanPending`: true for `status: 'pending'`; true for `ready` with `regenerating_day: 2`; false for `ready` with `regenerating_day: null`; false for `failed`.
  - `applyItemStatus`: changes only the targeted meal (and, in a second case, only the targeted exercise session), leaves other items and the input object unchanged, and returns a new object.
  - `describePlanOutcome`:
    - generate on `failed` with an error → `{ ok: false, message: 'Generation failed: <error>' }`
    - generate on `failed` with an empty error → message contains `unknown error`
    - generate on `ready` with `generation_error` → not ok, `'Generation failed: <error>'`
    - generate on `ready` without error → `{ ok: true, message: 'Wellness plan ready!' }`
    - regenerate with an error → not ok, `'Regeneration failed: <error>'`
    - regenerate without error → ok, `'<day_name> regenerated'`
  - `planQueryOptions` through a `QueryObserver` with fake timers and a mocked `getWellnessPlanById`:
    - polls while the plan is pending (status `pending`, then `ready`), then stops
    - when the final plan is `ready`, it writes it into `wellnessKeys.current(patientId)` (assert `client.getQueryData`)
    - a `failed` final plan is NOT written to the current cache
  - `generatePlanOptions`: on success seeds `wellnessKeys.detail(plan.id)` with the returned plan.
  - `regenerateDayOptions`: on success seeds the detail key with the returned plan (which has `regenerating_day` set).
  - `setItemStatusOptions` through `MutationObserver`:
    - on success the cached current plan shows the new status
    - while the request is pending the cache already shows the new status (optimistic); assert by holding the mocked API promise open, reading the cache, then resolving
    - when the API rejects, the cache is restored to the previous plan and the mutation rejects.
  - Use a helper that builds a minimal valid `WeeklyWellnessPlan` with 7 days, one meal and one exercise session on day 0.

- [ ] **Step 2: Run; confirm failures** (`./wellness` missing).

- [ ] **Step 3: Implement `wellness.ts`**

```ts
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
  onSuccess: (plan: WeeklyWellnessPlan) => client.setQueryData(wellnessKeys.detail(plan.id), plan),
})

export const regenerateDayOptions = (client: QueryClient) => ({
  mutationFn: (v: { planId: number; dayIndex: number }) => regenerateWellnessDay(v.planId, v.dayIndex),
  onSuccess: (plan: WeeklyWellnessPlan) => client.setQueryData(wellnessKeys.detail(plan.id), plan),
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
  onError: (_error: Error, _v: ItemStatusVars, context: { previous: WeeklyWellnessPlan | null | undefined } | undefined) => {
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
```

The snippet is a starting point written against the TanStack Query v5 types: where the installed types need an adjustment (for example the `context` type of `onError`, or `onSuccess` returning a value), make the smallest change and keep the tests as the specification. Never use `any`.

- [ ] **Step 4: Run the verification command.** Expected: green.
- [ ] **Step 5: Commit** — `feat(frontend): wellness query layer: polling, seeded mutations, optimistic item status`.

---

### Task 3: Migrate the wellness planner

**Files:**
- Modify: `frontend/app/dashboard/nutrition/wellness-planner/wellness-planner-tab-content.tsx`

**Interfaces:**
- Consumes: everything exported by `lib/queries/wellness.ts`, `useTimedOut` and `POLL_TIMEOUT_MS` from `lib/queries/polling.ts`.
- Produces: no new exports; the file's default export and the prop types of the card components keep their names. `SessionCard` and `MealCard` change their prop `onStatusChange` type to `(id: number, status: ItemStatus) => Promise<void>`.

- [ ] **Step 1: Read the whole file section from `SessionCard` (~line 545) to the end** (the status handlers, the main component and the render) before editing.

- [ ] **Step 2: Cards perform no API calls.**
  - In `SessionCard` and `MealCard`, `changeStatus` becomes `await onStatusChange(s.id, next)` (and `m.id`); the `try/catch` with `toast.error('Could not save — try again')` and the `saving` state stay.
  - Remove the `updateExerciseStatus` and `updateMealStatus` imports.

- [ ] **Step 3: Replace the main component's state and handlers** (the block from `const { user } = useAuth()` through `handleMealStatusChange`, and the loading and generating gates), keeping all other JSX. Target logic:

```tsx
  const { user } = useAuth()
  const pid = patientId || user?.id
  const pidKey = pid ? String(pid) : undefined
  const [selectedDay, setSelectedDay] = useState(0)
  const [showSheet, setShowSheet] = useState(false)
  const [job, setJob] = useState<({ token: number; planId: number } & PlanJob) | null>(null)
  const tokens = useRef(0)
  const announced = useRef(0)

  const current = useCurrentWellnessPlan(pidKey)
  const plan = current.data ?? null
  // A plan reloaded mid-regeneration carries regenerating_day, so polling resumes without a local job.
  const resumeId = plan && plan.regenerating_day !== null ? plan.id : null
  const polled = useWellnessPlan(job?.planId ?? resumeId, pidKey)
  const polledPlan = polled.data
  const polling = !!polledPlan && isPlanPending(polledPlan)
  const timedOut = useTimedOut(polling, POLL_TIMEOUT_MS)

  const generateMutation = useGeneratePlan()
  const regenerateMutation = useRegenerateDay()
  const setItemStatus = useSetItemStatus(pidKey)

  const generating =
    generateMutation.isPending || (job?.kind === 'generate' && polling && !timedOut)
  const regenDay: number | null = timedOut
    ? null
    : regenerateMutation.isPending
      ? (regenerateMutation.variables?.dayIndex ?? null)
      : polledPlan
        ? polledPlan.regenerating_day
        : (plan?.regenerating_day ?? null)

  // Announce each job's outcome once: the token changes per job, so a reused plan id cannot repeat a toast.
  useEffect(() => {
    if (!job || announced.current === job.token) return
    if (timedOut) {
      announced.current = job.token
      toast.error('Still processing — check back later')
      return
    }
    if (!polledPlan || isPlanPending(polledPlan)) return
    announced.current = job.token
    const outcome = describePlanOutcome(job, polledPlan)
    if (outcome.ok) toast.success(outcome.message)
    else toast.error(outcome.message)
    if (job.kind === 'generate' && polledPlan.status === 'ready') setSelectedDay(0)
  }, [job, polledPlan, timedOut])

  const handleGenerate = async (opts: GenerateWellnessPlanOptions) => {
    setShowSheet(false)
    try {
      // A plan already pending for this patient comes back as-is, so polling it is the same flow.
      const pending = await generateMutation.mutateAsync(opts)
      setJob({ kind: 'generate', planId: pending.id, token: ++tokens.current })
    } catch (e) {
      toast.error('Generation failed: ' + errorDetail(e))
    }
  }

  const handleRegenDay = async (dayIdx: number) => {
    if (!plan || regenDay !== null) return
    try {
      const next = await regenerateMutation.mutateAsync({ planId: plan.id, dayIndex: dayIdx })
      setJob({ kind: 'regenerate', dayIndex: dayIdx, planId: next.id, token: ++tokens.current })
    } catch (e) {
      toast.error('Regeneration failed: ' + errorDetail(e))
    }
  }

  const handleExerciseStatusChange = async (id: number, status: ItemStatus) => {
    await setItemStatus.mutateAsync({ kind: 'exercise', id, status })
  }
  const handleMealStatusChange = async (id: number, status: ItemStatus) => {
    await setItemStatus.mutateAsync({ kind: 'meal', id, status })
  }
```

  - Loading gate: `if (current.isLoading) return <WellnessSkeleton />` (the old `loading` state is gone; the "no patient id" case renders the empty state as before because the query is disabled and `isLoading` is false).
  - Keep `if (generating) return <GeneratingState />`.
  - Remove: the `plan`, `loading`, `generating`, `regenDay` `useState`s, `pollAbort`, the two effects (unmount abort, current-plan load), and the `setPlan` updaters.
  - Update imports: drop `getWellnessPlan`, `getWellnessPlanById`, `generateWellnessPlan`, `regenerateWellnessDay`, `pollUntil`, `useState`-only leftovers; add `GenerateWellnessPlanOptions` (type) from `@/lib/wellness-api`, the hooks and `describePlanOutcome`, `isPlanPending`, `PlanJob` from `@/lib/queries/wellness`, and `useTimedOut`, `POLL_TIMEOUT_MS` from `@/lib/queries/polling`.
  - The `GenerateSheet` prop `onGenerate` receives `handleGenerate` as before.

- [ ] **Step 4: Run the verification command.** `tsc` must be clean without `any` or loosened types; fix only compile errors that this migration causes.
- [ ] **Step 5: Manual-checklist items 3, 4, 6 and 7 from the spec** cannot be run by an agent: list them in your report as "for the owner" and do not claim they pass.
- [ ] **Step 6: Commit** — `refactor(frontend): the wellness planner reads and polls through the query layer`.

---

### Task 4: Documents query layer

**Files:**
- Create: `frontend/lib/queries/documents.ts`, `frontend/lib/queries/documents.test.ts`

**Interfaces:**
- Consumes: `documentKeys`, `pollWhile` (Task 1); from `@/lib/documents-api`: `listDocuments`, `getDocument`, `uploadDocument`, and the types `MedicalDocumentRow`, `MedicalDocumentListRow`.
- Produces in `documents.ts`:
  - `isDocumentPending(doc: { processing_status: string }): boolean`
  - `documentListQueryOptions(patientId: string)`: polled while any row is pending
  - `documentQueryOptions(id: string)`: polled while pending
  - `uploadDocumentOptions(client: QueryClient, patientId: string)`
  - hooks: `useDocuments(patientId: string)`, `useDocument(id: string | null)`, `useUploadDocument(patientId: string)`

- [ ] **Step 1: Write the failing tests** (`documents.test.ts`; mock `@/lib/documents-api`):
  - `isDocumentPending`: true only for `'pending'`.
  - List polling through a `QueryObserver` with fake timers: polls while any item is pending, stops once none is pending (responses: one pending row, then the same row `completed`).
  - Detail polling: polls while `pending`, stops on `completed` and on `failed`.
  - `uploadDocumentOptions`: on success, seeds `documentKeys.detail(doc.id)` with the full document and prepends it to the list cache (`{ items, total }` with `total` incremented); when no list is cached yet, it does not create one.
  - The list and detail polls survive a failed fetch (one rejected call between pending responses).

- [ ] **Step 2: Run; confirm failures.**

- [ ] **Step 3: Implement `documents.ts`**

```ts
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  getDocument,
  listDocuments,
  uploadDocument,
  type MedicalDocumentListRow,
  type MedicalDocumentRow,
} from '@/lib/documents-api'
import { documentKeys } from './keys'
import { pollWhile } from './polling'

type DocumentList = { items: MedicalDocumentListRow[]; total: number }

export const isDocumentPending = (doc: { processing_status: string }) => doc.processing_status === 'pending'

export const documentListQueryOptions = (patientId: string) => ({
  queryKey: documentKeys.list(patientId),
  queryFn: () => listDocuments(patientId) as Promise<DocumentList>,
  refetchInterval: pollWhile<DocumentList>((list) => list.items.some(isDocumentPending)),
})

export const documentQueryOptions = (id: string) => ({
  queryKey: documentKeys.detail(id),
  queryFn: () => getDocument(id),
  refetchInterval: pollWhile<MedicalDocumentRow>(isDocumentPending),
})

export const uploadDocumentOptions = (client: QueryClient, patientId: string) => ({
  mutationFn: (file: File) => uploadDocument(patientId, file),
  onSuccess: (doc: MedicalDocumentRow) => {
    client.setQueryData(documentKeys.detail(doc.id), doc)
    client.setQueryData<DocumentList>(documentKeys.list(patientId), (old) =>
      old ? { items: [doc, ...old.items], total: old.total + 1 } : old,
    )
  },
})

export function useDocuments(patientId: string) {
  return useQuery({ ...documentListQueryOptions(patientId), enabled: Boolean(patientId) })
}

export function useDocument(id: string | null) {
  return useQuery({ ...documentQueryOptions(id ?? ''), enabled: id !== null })
}

export function useUploadDocument(patientId: string) {
  return useMutation(uploadDocumentOptions(useQueryClient(), patientId))
}
```

Adapt types minimally to what `listDocuments` really returns (check `documents-api.ts`); never `any`.

- [ ] **Step 4: Run the verification command.** Expected: green.
- [ ] **Step 5: Commit** — `feat(frontend): documents query layer: polled list and detail, seeded upload`.

---

### Task 5: Migrate the medical documents section

**Files:**
- Modify: `frontend/components/care-circle/medical-documents-section.tsx`

**Interfaces:**
- Consumes: `useDocuments`, `useDocument`, `useUploadDocument`, `isDocumentPending` (Task 4); `useTimedOut`, `POLL_TIMEOUT_MS` (Task 1).
- Produces: no new exports; `MedicalDocumentsSection` and `MedicalDocumentsSectionProps` keep their names and props.

- [ ] **Step 1: Read the whole component** (the diff against the file as it stands today, lines 1–330) before editing.

- [ ] **Step 2: Replace the data state and handlers.** Target logic (all other JSX and the helper functions stay):

```tsx
  const { user } = useAuth()
  const [internalPatientId, setInternalPatientId] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const [downloadBusy, setDownloadBusy] = useState(false)

  const isPatient = user?.role === 'patient'
  const useLinkedScope = typeof linkedPatientId === 'string' && !isPatient
  const patientId = (isPatient ? (user?.id ?? '') : useLinkedScope ? linkedPatientId : internalPatientId).trim()

  const list = useDocuments(patientId)
  const items = list.data?.items ?? []
  // A selection that is not in the current patient's list falls back to the first row, so a patient switch cannot show stale data.
  const effectiveId = selectedId && items.some((d) => d.id === selectedId) ? selectedId : (items[0]?.id ?? null)
  const detail = useDocument(effectiveId)
  const selected = detail.data ?? items.find((d) => d.id === effectiveId) ?? null

  const upload = useUploadDocument(patientId)
  const uploading = upload.isPending
  const selectedPending = !!selected && isDocumentPending(selected)
  const timedOut = useTimedOut(selectedPending, POLL_TIMEOUT_MS)

  const failureMessage =
    selected?.processing_status === 'failed' ? (selected.error_message || 'Document processing failed') : null
  const error =
    downloadError ??
    (upload.error ? upload.error.message : null) ??
    (list.error ? list.error.message : null) ??
    failureMessage ??
    (timedOut ? 'Still processing — check back later' : null)

  const onUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const input = e.target
    const file = input.files?.[0]
    if (!file || !patientId) return
    setDownloadError(null)
    try {
      const doc = await upload.mutateAsync(file)
      setSelectedId(doc.id)
    } catch {
      // the mutation error is shown through `error` above
    } finally {
      input.value = ''
    }
  }
```

  - Keep `useEffect` for `setInternalPatientId('')` when a patient user loads (it is unrelated to data loading).
  - In `onDownload`, replace `setError(...)` with `setDownloadError(...)`, and clear it at the start with `setDownloadError(null)`.
  - The list row `onClick={() => setSelected(d)}` becomes `onClick={() => setSelectedId(d.id)}`; the row highlight uses `effectiveId === d.id`.
  - The `loading` state is gone (nothing in the JSX read it other than the removed `resolveDocuments`; if the JSX does use it, use `list.isLoading`).
  - The "Analyzing Document..." line shows while `uploading || selectedPending`.
  - Remove: `resolveDocuments`, the `pollAbort` and `currentPatientId` refs, the unmount-abort effect, the `items`/`selected`/`loading`/`error`/`uploading` states, and the imports of `pollUntil`, `getDocument`, `listDocuments`, `uploadDocument`, `useCallback`, `useRef` (keep `requestDocumentDownload` and the types still used).

- [ ] **Step 3: Run the verification command.** `tsc` must be clean without `any` or loosened types.
- [ ] **Step 4: Manual-checklist items 1 and 2 from the spec** cannot be run by an agent: list them in your report as "for the owner" and do not claim they pass.
- [ ] **Step 5: Commit** — `refactor(frontend): the documents section reads and polls through the query layer`.

---

### Task 6: Remove `pollUntil` and update the docs

**Files:**
- Delete: `frontend/lib/poll.ts`, `frontend/lib/poll.test.ts`
- Modify: `AGENTS.md`, `docs/superpowers/specs/2026-10-15-query-data-layer-design.md` (status line only)

- [ ] **Step 1: Confirm nothing imports the helper:** `git grep -n "lib/poll\|pollUntil" -- frontend` returns only `poll.ts` and `poll.test.ts` themselves. If anything else matches, stop and report.
- [ ] **Step 2: Delete both files.** Run `pnpm test && pnpm exec tsc --noEmit && pnpm build`.
- [ ] **Step 3: Docs.**
  - `AGENTS.md` "Where things are going": the phase 4 line says 4a is done and 4b is implemented (`frontend/lib/queries/`, spec and plan links `docs/superpowers/specs/2026-10-15-query-data-layer-design.md` and `docs/superpowers/plans/2026-10-15-query-data-layer.md`); do not rewrite other lines.
  - `AGENTS.md` "Architecture rules": one bullet, "**Frontend data loading:** screens read and poll backend data through the hooks in `frontend/lib/queries/` (TanStack Query over the typed API modules). New screens use them; do not hand-roll fetch effects or polling loops. Keys always include the patient or resource id. Screens not yet migrated still use `useEffect` loaders."
  - The spec's status line: "implemented (phase 4b); remaining screens migrate one at a time with the same hooks pattern".
- [ ] **Step 4: Append the manual checklist to your report** (copy the seven items from the spec) as "for the owner, before merge", and say which two screens it covers.
- [ ] **Step 5: Commit** — `refactor(frontend): remove pollUntil; docs for the query data layer`.

---

Docs for the whole plan land in Task 6. Each earlier task adds its own tests.
