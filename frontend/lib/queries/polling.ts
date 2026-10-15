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
