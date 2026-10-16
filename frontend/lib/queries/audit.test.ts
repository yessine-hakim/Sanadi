import { QueryClient } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { listAccessEvents, type AccessEvent, type AccessEventList } from '@/lib/audit-api'
import { auditKeys } from './keys'
import { accessLogQueryOptions, flattenAccessEvents } from './audit'

vi.mock('@/lib/audit-api', () => ({ listAccessEvents: vi.fn() }))

const event = (id: number): AccessEvent => ({
  id,
  occurred_at: '2026-10-16T10:00:00Z',
  actor_name: 'Dr Who',
  actor_role: 'doctor',
  action: 'view',
  resource_label: 'medical documents',
  outcome: 'allowed',
})
const page = (count: number, total: number): AccessEventList => ({
  items: Array.from({ length: count }, (_, i) => event(i + 1)),
  total,
})

beforeEach(() => vi.resetAllMocks())

describe('auditKeys', () => {
  it('differs per patient and includes the id', () => {
    expect(auditKeys.access('7')).not.toEqual(auditKeys.access('8'))
    expect(auditKeys.access('7')).toContain('7')
  })
})

describe('accessLogQueryOptions', () => {
  const options = accessLogQueryOptions('7')
  const next = (loaded: AccessEventList[]) =>
    options.getNextPageParam(loaded[loaded.length - 1], loaded, loaded.length, loaded.map((_, i) => i + 1))

  it('keys on the patient and is not polled', () => {
    expect(options.queryKey).toEqual(auditKeys.access('7'))
    expect('refetchInterval' in options).toBe(false)
  })

  it('asks for the next page while fewer items are loaded than the total', () => {
    expect(next([page(20, 25)])).toBe(2)
    expect(next([page(20, 25), page(5, 25)])).toBeUndefined()
  })

  it('stops on an empty first page', () => {
    expect(next([page(0, 0)])).toBeUndefined()
  })

  it('fetches each page by its number', async () => {
    vi.mocked(listAccessEvents).mockResolvedValueOnce(page(20, 25)).mockResolvedValueOnce(page(5, 25))
    const client = new QueryClient()
    const data = await client.fetchInfiniteQuery({ ...options, pages: 2 })
    expect(vi.mocked(listAccessEvents).mock.calls).toEqual([[1], [2]])
    expect(data.pages.flatMap((p) => p.items)).toHaveLength(25)
  })
})

describe('flattenAccessEvents', () => {
  it('keeps order and collapses an event repeated across pages', () => {
    const pages = [page(3, 5), { items: [event(3), event(4)], total: 5 }]
    expect(flattenAccessEvents(pages).map((e) => e.id)).toEqual([1, 2, 3, 4])
  })

  it('handles no pages', () => {
    expect(flattenAccessEvents(undefined)).toEqual([])
  })
})
