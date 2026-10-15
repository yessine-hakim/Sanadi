import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { pollUntil } from './poll'

describe('pollUntil', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('resolves when isDone becomes true', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(1).mockResolvedValueOnce(2).mockResolvedValueOnce(3)
    const p = pollUntil(fetcher, (v: number) => v === 3, { intervalMs: 1000 })
    await vi.advanceTimersByTimeAsync(2000)
    await expect(p).resolves.toBe(3)
    expect(fetcher).toHaveBeenCalledTimes(3)
  })

  it('rejects on timeout', async () => {
    const fetcher = vi.fn().mockResolvedValue('pending')
    const p = pollUntil(fetcher, () => false, { intervalMs: 1000, timeoutMs: 5000 })
    const assertion = expect(p).rejects.toThrow('Timed out waiting for the job to finish')
    await vi.advanceTimersByTimeAsync(10_000)
    await assertion
    const calls = fetcher.mock.calls.length
    await vi.advanceTimersByTimeAsync(10_000)
    expect(fetcher).toHaveBeenCalledTimes(calls)
  })

  it('stops polling after abort', async () => {
    const ctrl = new AbortController()
    const fetcher = vi.fn().mockResolvedValue('pending')
    const p = pollUntil(fetcher, () => false, { intervalMs: 1000, signal: ctrl.signal })
    const assertion = expect(p).rejects.toMatchObject({ name: 'AbortError' })
    await vi.advanceTimersByTimeAsync(1000)
    const calls = fetcher.mock.calls.length
    ctrl.abort()
    await assertion
    await vi.advanceTimersByTimeAsync(10_000)
    expect(fetcher).toHaveBeenCalledTimes(calls)
  })

  it('rejects with the abort reason even when aborted mid-wait', async () => {
    const ctrl = new AbortController()
    const reason = new Error('left the page')
    const p = pollUntil(vi.fn().mockResolvedValue('pending'), () => false, { intervalMs: 5000, signal: ctrl.signal })
    const assertion = expect(p).rejects.toBe(reason)
    await vi.advanceTimersByTimeAsync(100)
    ctrl.abort(reason)
    await assertion
  })

  it('rejects immediately without fetching when already aborted', async () => {
    const ctrl = new AbortController()
    ctrl.abort()
    const fetcher = vi.fn().mockResolvedValue('x')
    await expect(pollUntil(fetcher, () => true, { signal: ctrl.signal })).rejects.toBe(ctrl.signal.reason)
    expect(fetcher).not.toHaveBeenCalled()
  })

  it('keeps polling through a transient fetch error', async () => {
    const fetcher = vi.fn().mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce('done')
    const p = pollUntil(fetcher, (v: string) => v === 'done', { intervalMs: 1000 })
    await vi.advanceTimersByTimeAsync(1000)
    await expect(p).resolves.toBe('done')
    expect(fetcher).toHaveBeenCalledTimes(2)
  })

  it('rejects when isDone throws instead of retrying', async () => {
    const fetcher = vi.fn().mockResolvedValue('x')
    const boom = new Error('bad predicate')
    await expect(
      pollUntil(fetcher, () => {
        throw boom
      }),
    ).rejects.toBe(boom)
    expect(fetcher).toHaveBeenCalledTimes(1)
  })
})
