# Frontend data layer with TanStack Query (phase 4b)

Date: 2026-10-15 · Status: implemented (phase 4b); remaining screens migrate one at a time with the same hooks pattern
Phase **4b** of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md). It follows phase 4a, [typed API contracts](2026-10-15-typed-api-contracts-design.md), which is merged to main (PR #2). The earlier [brainstorm notes](2026-10-15-typed-api-client-brainstorm.md) stay as history.

## Goal

Data loading and job polling on the frontend go through one data layer, so screens stop hand-rolling loading flags, abort controllers and polling loops, and stop showing stale data.

**Success criteria**
- `@tanstack/react-query` is installed, with a `QueryClientProvider` at the app root and defaults that match today's behaviour.
- A query layer (`frontend/lib/queries/`) wraps the existing `documents-api` and `wellness-api` functions with key factories and hooks.
- The wellness planner and the medical documents section use those hooks. The polling in both screens comes from the data layer, and `pollUntil` is deleted.
- Reloading the planner while a day is regenerating resumes the spinner and the polling.
- Switching patient while a document is processing cannot show the other patient's data or error.
- The pure logic (polling interval, keys, optimistic update) is covered by Vitest tests that run in the existing node environment.

## Decisions (from the owner)

- **Scope:** the foundation plus the two screens that poll today (the wellness planner and the documents section). Everything else migrates later, one screen per plan. Rejected: also migrating the four largest pages in this spec; and foundation only with no screen migrated.
- **Approach:** query-driven polling, with the job flags derived from cached data. Rejected: keeping imperative handlers and looping `fetchQuery`, and keeping `pollUntil` beside Query.

## Current state (2026-10-15)

- Only three call sites poll, all through `frontend/lib/poll.ts` `pollUntil`: planner generate and regenerate-day (`wellness-planner-tab-content.tsx`), and document upload (`components/care-circle/medical-documents-section.tsx`).
- Other loading is hand-rolled: about 91 `useEffect` calls across `app` and `components`, with no caching and no shared loading or error state.
- The planner holds `plan`, `loading`, `generating`, `regenDay` and a `pollAbort` ref in local state. The documents section holds `items`, `selected`, `uploading`, `error` and a `pollAbort` ref.
- The typed client from 4a (`frontend/lib/api/client.ts`) and the converted `documents-api` and `wellness-api` modules are the fetchers. Errors are `Error` objects whose message is the raw response text, read through `frontend/lib/error-detail.ts`.
- React 19 and Next 16 are in place. There is no TanStack Query, SWR or DOM test library, and Vitest runs in the `node` environment.
- Known gap that stays: `GET /api/v1/nutrition/wellness-plan/current` returns only `ready` plans, so a reload during a full plan generation shows no plan. A reload during a day regeneration is fine, because the plan is `ready` and carries `regenerating_day`.

## Scope

**In:**
1. `@tanstack/react-query` and the provider.
2. `frontend/lib/queries/documents.ts` and `wellness.ts`, and the polling helper.
3. Migration of the planner and the documents section to the hooks.
4. Deleting `lib/poll.ts` and `lib/poll.test.ts`.
5. Tests and doc updates.

**Out:**
- Migrating any other screen or data loader.
- Splitting the large pages (they ride along with later migrations).
- DOM component tests (jsdom and Testing Library).
- Making the current-plan endpoint return pending plans.
- zod or runtime response validation.

## Design

### 1. Foundation

- Add `@tanstack/react-query` as a runtime dependency with an exact pin. The pin is a 5.x release at least two weeks old, chosen when the plan is written (`pnpm view @tanstack/react-query time`).
- `frontend/app/providers.tsx` creates one `QueryClient` (in `useState`, so it is created once per browser session) and wraps the existing providers in `QueryClientProvider`.
- Defaults match today's behaviour: `refetchOnWindowFocus: false`, `retry: 1` for queries, `retry: false` for mutations, `staleTime: 30_000`.
- Errors stay as the typed client throws them: an `Error` whose message is the raw response text.

### 2. Query layer

- `frontend/lib/queries/keys.ts` holds key factories. Every key includes the patient or resource id:
  - `documentKeys.list(patientId)`, `documentKeys.detail(id)`
  - `wellnessKeys.current(patientId)`, `wellnessKeys.detail(id)`
- `frontend/lib/queries/documents.ts`:
  - `useDocuments(patientId)`: the list, polled while any row is `pending`.
  - `useDocument(id)`: the detail, polled while `pending`.
  - `useUploadDocument()`: a mutation that adds the pending row to the list cache on success.
- `frontend/lib/queries/wellness.ts`:
  - `useCurrentWellnessPlan(patientId)`.
  - `useWellnessPlan(id)`: polled while the plan is `pending` or has a `regenerating_day`; on a final result it writes the plan into the current-plan cache.
  - `useGeneratePlan()` and `useRegenerateDay()`: mutations.
  - `useSetItemStatus()`: optimistic update of the cached plan with rollback on error, for the meal and exercise status toggles.
- The hooks call the existing `documents-api` and `wellness-api` functions; those modules are not rewritten.

### 3. Polling

- `frontend/lib/queries/polling.ts` exports `pollWhile(isPending, { intervalMs = 2000, timeoutMs = 600_000 })`. It returns the function TanStack Query accepts as `refetchInterval`: the interval while `isPending(data)` is true, `false` once the data is final or the deadline has passed. The deadline is measured from the first poll of that query.
- A fetch error does not stop polling (matching `pollUntil`: errors are retried until the timeout).
- A hook exposes `timedOut` when the data is still pending after the deadline.
- When the last component using a query unmounts, polling stops. No abort controllers are written by hand.

### 4. Screen migration

**Wellness planner (`wellness-planner-tab-content.tsx`)**
- `plan` comes from `useCurrentWellnessPlan(pid)`; the `loading` state and the `getWellnessPlan` effect go.
- Generate stores the returned plan id as `activePlanId`; `useWellnessPlan(activePlanId)` polls it. `generating` is the generate mutation or a polled plan with status `pending`. `regenDay` is the polled plan's `regenerating_day`.
- Reload mid-regeneration resumes: the current plan carries `regenerating_day`, so the screen polls it.
- The ready, failed and regenerated toasts fire once on the pending-to-final transition, guarded by a ref so React strict mode cannot double-fire them. A final plan with `generation_error` still shows the error and keeps the plan, as today.
- The `pollAbort` ref, the manual abort handling and the `loading`, `generating` and `regenDay` states are removed. `selectedDay` stays local.
- The meal and exercise status handlers use `useSetItemStatus` (optimistic, with rollback), replacing the `setPlan` updaters.
- The 409 detail from generate and regenerate-day still reaches the existing error UI through `errorDetail`.

**Documents section (`medical-documents-section.tsx`)**
- `useDocuments(patientId)` replaces the `resolveDocuments` effect. The selected document is stored as an id, and `useDocument(selectedId)` polls it while pending, because list rows are the light version without extraction data.
- `useUploadDocument` replaces the manual upload and polling code.
- A failed document shows its `error_message` from the data. Keys include the patient id, so a patient switch mid-poll cannot show another patient's data or error.

### 5. Error handling and testing

- **Errors:** queries surface the typed client's raw-text `Error`; screens show `errorDetail(error)`. Mutation failures toast. When `timedOut` is true the screen shows a "still processing, check back later" state instead of an error toast.
- **Tests (Vitest, node environment, no new test dependencies):**
  - `polling.test.ts`: `pollWhile` returns the interval while pending, `false` on a final status, and `false` after the timeout (fake timers).
  - `queries.test.ts`, using a `QueryClient` and `QueryObserver` with a mocked `fetch` and fake timers:
    - polling continues while `pending` and stops on a final status
    - polling continues through a fetch error
    - polling stops after the timeout, and when the last observer unsubscribes
    - the optimistic status update rolls back on error
    - key factories give different keys for different patients
- **Screens:** `tsc`, `pnpm build` and the manual checklist below.
- **Manual checklist (run before merge):**
  1. Upload a document and watch it go `pending` then `completed`; a failing upload shows its `error_message`.
  2. Switch patient while a document is processing; the other patient's list and error never appear.
  3. Generate a plan; the spinner, then the plan, then one toast.
  4. Regenerate a day; only that day shows the spinner, then one toast.
  5. Leave the planner mid-poll and come back; no console errors, no leaked requests (check the network tab).
  6. Reload mid-regeneration; the spinner and polling resume.
  7. Toggle a meal's status, with the network offline for one toggle; the optimistic change rolls back.
  8. Log out as one user and log in as another in the same tab; no data from the first user appears.
- **Cleanup:** after both screens are migrated, a grep confirms nothing imports `lib/poll`, then `lib/poll.ts` and `lib/poll.test.ts` are deleted.

## Risks

- **Behaviour regressions in the two screens.** They change from imperative handlers to derived state, and nothing automated renders them. Mitigation: the logic lives in tested helpers, and the manual checklist runs before merge.
- **Cache and optimistic-update bugs** (a stale current plan after a poll finishes). Mitigation: the polled query writes its final result into the current-plan cache; tests cover the cache write and the rollback.
- **Double toasts.** React strict mode and refetches can re-run effects. Mitigation: a ref guard keyed by plan id and transition, and a test for the pure guard function.
- **Polling cost.** The documents list polls while any row is pending, one request per interval. Acceptable at this scale.

## Open items for the plan

- The exact `@tanstack/react-query` version to pin.
- Where the `QueryClient` defaults live (`providers.tsx` or a small `lib/queries/client.ts`), and whether the polling helper reads its start time from query state or from the hook.
- A follow-up spec for DOM component tests, if the manual checklist proves too thin.
