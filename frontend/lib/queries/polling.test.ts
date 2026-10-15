import { QueryClient, QueryObserver, environmentManager } from '@tanstack/react-query'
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
  beforeEach(() => {
    // TanStack disables refetchInterval when it thinks it runs on a server (no `window`, as in vitest's node env).
    environmentManager.setIsServer(() => false)
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
    environmentManager.setIsServer(() => typeof window === 'undefined')
  })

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
