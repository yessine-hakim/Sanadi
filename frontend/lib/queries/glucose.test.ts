import { MutationObserver, QueryClient, QueryObserver } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  addGlucose,
  deleteGlucose,
  getLabTrends,
  importGlucoseCsv,
  listGlucose,
  undoGlucoseImport,
  type GlucoseList,
} from '@/lib/glucose-api'
import { glucoseKeys, labTrendKeys } from './keys'
import {
  addGlucoseOptions,
  deleteGlucoseOptions,
  glucoseListQueryOptions,
  importGlucoseOptions,
  labTrendsQueryOptions,
  undoImportOptions,
} from './glucose'

vi.mock('@/lib/glucose-api', () => ({
  addGlucose: vi.fn(),
  deleteGlucose: vi.fn(),
  getLabTrends: vi.fn(),
  importGlucoseCsv: vi.fn(),
  listGlucose: vi.fn(),
  undoGlucoseImport: vi.fn(),
}))

const newClient = () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } })
const emptyList = { items: [], total: 0, summary: {}, daily: [] } as unknown as GlucoseList

beforeEach(() => vi.resetAllMocks())

describe('keys', () => {
  it('contain the patient id and days', () => {
    expect(glucoseKeys.list('p1', 7)).toEqual(expect.arrayContaining(['p1', 7]))
    expect(labTrendKeys.list('p1')).toContain('p1')
  })

  it('all() is a prefix of list()', () => {
    expect(glucoseKeys.list('p1', 30).slice(0, glucoseKeys.all('p1').length)).toEqual(glucoseKeys.all('p1'))
  })
})

describe('query options', () => {
  it('key and fetch the glucose list for the patient and window', async () => {
    vi.mocked(listGlucose).mockResolvedValue(emptyList)
    const opts = glucoseListQueryOptions('p1', 14)
    expect(opts.queryKey).toEqual(glucoseKeys.list('p1', 14))
    await new QueryObserver(newClient(), opts).refetch()
    expect(listGlucose).toHaveBeenCalledWith('p1', 14)
  })

  it('key and fetch the lab trends for the patient', async () => {
    vi.mocked(getLabTrends).mockResolvedValue({ analytes: [], skipped: 0 })
    const opts = labTrendsQueryOptions('p1')
    expect(opts.queryKey).toEqual(labTrendKeys.list('p1'))
    await new QueryObserver(newClient(), opts).refetch()
    expect(getLabTrends).toHaveBeenCalledWith('p1')
  })
})

describe('mutations', () => {
  const seed = (client: QueryClient) => {
    for (const p of ['p1', 'p2']) for (const d of [7, 30]) client.setQueryData(glucoseKeys.list(p, d), emptyList)
  }
  const stale = (client: QueryClient, p: string, d: number) =>
    client.getQueryState(glucoseKeys.list(p, d))?.isInvalidated

  it('adding a reading invalidates that patient’s lists only', async () => {
    const client = newClient()
    seed(client)
    vi.mocked(addGlucose).mockResolvedValue({} as never)
    await new MutationObserver(client, addGlucoseOptions(client, 'p1')).mutate({ mg_dl: 110 })
    expect(addGlucose).toHaveBeenCalledWith({ mg_dl: 110 })
    expect(stale(client, 'p1', 7)).toBe(true)
    expect(stale(client, 'p1', 30)).toBe(true)
    expect(stale(client, 'p2', 7)).toBe(false)
    expect(stale(client, 'p2', 30)).toBe(false)
  })

  it('deleting a reading invalidates that patient’s lists only', async () => {
    const client = newClient()
    seed(client)
    vi.mocked(deleteGlucose).mockResolvedValue(undefined)
    await new MutationObserver(client, deleteGlucoseOptions(client, 'p1')).mutate(5)
    expect(deleteGlucose).toHaveBeenCalledWith(5)
    expect(stale(client, 'p1', 7)).toBe(true)
    expect(stale(client, 'p2', 30)).toBe(false)
  })

  it('does not invalidate when the call fails', async () => {
    const client = newClient()
    seed(client)
    vi.mocked(addGlucose).mockRejectedValue(new Error('400'))
    await expect(new MutationObserver(client, addGlucoseOptions(client, 'p1')).mutate({ mg_dl: 1 })).rejects.toThrow()
    expect(stale(client, 'p1', 7)).toBe(false)
  })

  it('importing a CSV invalidates that patient’s lists only', async () => {
    const client = newClient()
    seed(client)
    const file = new File(['x'], 'g.csv')
    vi.mocked(importGlucoseCsv).mockResolvedValue({} as never)
    await new MutationObserver(client, importGlucoseOptions(client, 'p1')).mutate({ file, dateOrder: 'dmy' })
    expect(importGlucoseCsv).toHaveBeenCalledWith(file, 'dmy')
    expect(stale(client, 'p1', 7)).toBe(true)
    expect(stale(client, 'p1', 30)).toBe(true)
    expect(stale(client, 'p2', 7)).toBe(false)
  })

  it('a failed import does not invalidate', async () => {
    const client = newClient()
    seed(client)
    vi.mocked(importGlucoseCsv).mockRejectedValue(new Error('400'))
    await expect(
      new MutationObserver(client, importGlucoseOptions(client, 'p1')).mutate({ file: new File(['x'], 'g.csv') }),
    ).rejects.toThrow()
    expect(stale(client, 'p1', 7)).toBe(false)
  })

  it('undoing an import invalidates that patient’s lists only', async () => {
    const client = newClient()
    seed(client)
    vi.mocked(undoGlucoseImport).mockResolvedValue(undefined)
    await new MutationObserver(client, undoImportOptions(client, 'p1')).mutate('b-1')
    expect(undoGlucoseImport).toHaveBeenCalledWith('b-1')
    expect(stale(client, 'p1', 7)).toBe(true)
    expect(stale(client, 'p2', 30)).toBe(false)
  })
})
