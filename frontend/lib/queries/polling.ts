import { useEffect, useState } from 'react'
import type { Query, QueryKey } from '@tanstack/react-query'

export const POLL_INTERVAL_MS = 2000
export const POLL_TIMEOUT_MS = 600_000

export type PollOptions = { intervalMs?: number; timeoutMs?: number }

// Module-level, keyed by Query: TanStack re-evaluates `refetchInterval` with fresh options on every render, so a
// clock held per `pollWhile(...)` call would restart whenever a screen calls it inline.
const clocks = new WeakMap<object, { start: number; stoppedAt?: number }>()

/**
 * `refetchInterval` for a job that is polled while `isPending(data)`: the interval until the data is final or
 * the timeout passes (measured from the first tick of that query), then `false`. Fetch errors keep polling.
 * Safe to call inline on every render: the clock lives with the Query, not with this call. After a timeout the
 * query stays stopped through re-renders; a newer fetch result (manual refetch) opens a fresh window.
 * Every observer of one query must pass the same `pollWhile` options, since they share that query's clock.
 */
export function pollWhile<TData>(
  isPending: (data: TData) => boolean,
  { intervalMs = POLL_INTERVAL_MS, timeoutMs = POLL_TIMEOUT_MS }: PollOptions = {},
) {
  return (query: Query<TData, Error, TData, QueryKey>): number | false => {
    const data = query.state.data
    if (data !== undefined && !isPending(data)) {
      clocks.delete(query)
      return false
    }
    let clock = clocks.get(query)
    if (clock?.stoppedAt !== undefined) {
      if (clock.stoppedAt === query.state.dataUpdatedAt) return false
      clock = undefined
    }
    const now = Date.now()
    if (!clock) {
      clock = { start: now }
      clocks.set(query, clock)
    }
    if (now - clock.start >= timeoutMs) {
      // Not while a fetch is in flight or paused (offline): its result will land with a newer dataUpdatedAt and must not reopen the window.
      if (query.state.fetchStatus === 'idle') clock.stoppedAt = query.state.dataUpdatedAt
      return false
    }
    return intervalMs
  }
}

/**
 * True once `active` has stayed true for `ms`; resets when `active` goes false. A changed `resetKey` (e.g. a job's
 * token) restarts the window and clears the result in the same render, so a new job never reads the last one's timeout.
 */
export function useTimedOut(active: boolean, ms: number, resetKey?: unknown): boolean {
  const [expired, setExpired] = useState<{ key: unknown } | null>(null)
  useEffect(() => {
    setExpired(null)
    if (!active) return
    const timer = setTimeout(() => setExpired({ key: resetKey }), ms)
    return () => clearTimeout(timer)
  }, [active, ms, resetKey])
  return active && expired !== null && Object.is(expired.key, resetKey)
}
