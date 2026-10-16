import { MutationObserver, QueryClient, QueryObserver } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  getDocument,
  listDocuments,
  uploadDocument,
  type MedicalDocumentListRow,
  type MedicalDocumentRow,
} from '@/lib/documents-api'
import { documentKeys } from './keys'
import { useFakeTimersAsClient } from './test-env'
import {
  documentListQueryOptions,
  documentQueryOptions,
  isDocumentPending,
  uploadDocumentOptions,
} from './documents'

vi.mock('@/lib/documents-api', () => ({
  getDocument: vi.fn(),
  listDocuments: vi.fn(),
  uploadDocument: vi.fn(),
}))

type Status = MedicalDocumentRow['processing_status']

function makeDoc(overrides: Partial<MedicalDocumentRow> = {}): MedicalDocumentRow {
  return {
    id: 'd1',
    patient_id: 'p1',
    original_filename: 'lab.pdf',
    mime_type: 'application/pdf',
    document_type_detected: null,
    processing_status: 'pending',
    llm_refinement_status: 'skipped',
    created_at: '2026-10-15T10:00:00Z',
    extracted_json: null,
    raw_ocr_text: '',
    error_message: '',
    ...overrides,
  }
}

const row = (status: Status, id = 'd1'): MedicalDocumentListRow => makeDoc({ id, processing_status: status })
const list = (...items: MedicalDocumentListRow[]) => ({ items, total: items.length })

const newClient = () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } })

beforeEach(() => vi.resetAllMocks())

describe('isDocumentPending', () => {
  it('is true only for pending', () => {
    expect(isDocumentPending({ processing_status: 'pending' })).toBe(true)
    expect(isDocumentPending({ processing_status: 'completed' })).toBe(false)
    expect(isDocumentPending({ processing_status: 'failed' })).toBe(false)
  })
})

describe('documentListQueryOptions', () => {
  useFakeTimersAsClient()

  const observe = (client: QueryClient) =>
    new QueryObserver(client, documentListQueryOptions('p1')).subscribe(() => {})

  it('keys on the patient', () =>
    expect(documentListQueryOptions('p1').queryKey).toEqual(documentKeys.list('p1')))

  it('polls while any row is pending, then stops', async () => {
    const client = newClient()
    vi.mocked(listDocuments)
      .mockResolvedValueOnce(list(row('pending'), row('completed', 'd2')))
      .mockResolvedValue(list(row('completed'), row('completed', 'd2')))
    const unsubscribe = observe(client)
    try {
      await vi.advanceTimersByTimeAsync(0)
      expect(listDocuments).toHaveBeenCalledTimes(1)
      await vi.advanceTimersByTimeAsync(2000)
      expect(listDocuments).toHaveBeenCalledTimes(2)
      await vi.advanceTimersByTimeAsync(20_000)
      expect(listDocuments).toHaveBeenCalledTimes(2)
    } finally {
      unsubscribe()
    }
  })

  it('does not poll an empty list', async () => {
    const client = newClient()
    vi.mocked(listDocuments).mockResolvedValue(list())
    const unsubscribe = observe(client)
    try {
      await vi.advanceTimersByTimeAsync(20_000)
      expect(listDocuments).toHaveBeenCalledTimes(1)
    } finally {
      unsubscribe()
    }
  })

  it('keeps polling after a failed fetch', async () => {
    const client = newClient()
    vi.mocked(listDocuments)
      .mockResolvedValueOnce(list(row('pending')))
      .mockRejectedValueOnce(new Error('500'))
      .mockResolvedValue(list(row('completed')))
    const unsubscribe = observe(client)
    try {
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(2000)
      expect(listDocuments).toHaveBeenCalledTimes(2)
      await vi.advanceTimersByTimeAsync(2000)
      expect(listDocuments).toHaveBeenCalledTimes(3)
      expect(client.getQueryData(documentKeys.list('p1'))).toEqual(list(row('completed')))
      await vi.advanceTimersByTimeAsync(20_000)
      expect(listDocuments).toHaveBeenCalledTimes(3)
    } finally {
      unsubscribe()
    }
  })
})

describe('documentQueryOptions', () => {
  useFakeTimersAsClient()

  const observe = (client: QueryClient) => new QueryObserver(client, documentQueryOptions('d1')).subscribe(() => {})

  it.each<Status>(['completed', 'failed'])('polls while pending, then stops on %s', async (final) => {
    const client = newClient()
    vi.mocked(getDocument)
      .mockResolvedValueOnce(makeDoc({ processing_status: 'pending' }))
      .mockResolvedValue(makeDoc({ processing_status: final }))
    const unsubscribe = observe(client)
    try {
      await vi.advanceTimersByTimeAsync(0)
      expect(getDocument).toHaveBeenCalledTimes(1)
      await vi.advanceTimersByTimeAsync(2000)
      expect(getDocument).toHaveBeenCalledTimes(2)
      await vi.advanceTimersByTimeAsync(20_000)
      expect(getDocument).toHaveBeenCalledTimes(2)
      expect(client.getQueryData(documentKeys.detail('d1'))).toMatchObject({ processing_status: final })
    } finally {
      unsubscribe()
    }
  })

  it('keeps polling after a failed fetch', async () => {
    const client = newClient()
    vi.mocked(getDocument)
      .mockResolvedValueOnce(makeDoc())
      .mockRejectedValueOnce(new Error('500'))
      .mockResolvedValue(makeDoc({ processing_status: 'completed' }))
    const unsubscribe = observe(client)
    try {
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(2000)
      expect(getDocument).toHaveBeenCalledTimes(2)
      await vi.advanceTimersByTimeAsync(2000)
      expect(getDocument).toHaveBeenCalledTimes(3)
      await vi.advanceTimersByTimeAsync(20_000)
      expect(getDocument).toHaveBeenCalledTimes(3)
    } finally {
      unsubscribe()
    }
  })
})

describe('uploadDocumentOptions', () => {
  useFakeTimersAsClient()

  const file = new File(['x'], 'lab.pdf')
  const upload = (client: QueryClient) => new MutationObserver(client, uploadDocumentOptions(client, 'p1')).mutate(file)

  it('seeds the detail key and prepends to a cached list', async () => {
    const client = newClient()
    const existing = row('completed', 'd0')
    client.setQueryData(documentKeys.list('p1'), list(existing))
    const uploaded = makeDoc({ id: 'd9' })
    vi.mocked(uploadDocument).mockResolvedValue(uploaded)
    await new MutationObserver(client, uploadDocumentOptions(client, 'p1')).mutate(file)
    expect(uploadDocument).toHaveBeenCalledWith('p1', file)
    expect(client.getQueryData(documentKeys.detail('d9'))).toEqual(uploaded)
    expect(client.getQueryData(documentKeys.list('p1'))).toEqual({ items: [uploaded, existing], total: 2 })
  })

  it('does not create a list when none is cached', async () => {
    const client = newClient()
    const uploaded = makeDoc({ id: 'd9' })
    vi.mocked(uploadDocument).mockResolvedValue(uploaded)
    await new MutationObserver(client, uploadDocumentOptions(client, 'p1')).mutate(file)
    expect(client.getQueryData(documentKeys.detail('d9'))).toEqual(uploaded)
    expect(client.getQueryData(documentKeys.list('p1'))).toBeUndefined()
  })

  it('starts list polling for the prepended pending row', async () => {
    const client = newClient()
    vi.mocked(listDocuments).mockResolvedValue(list(row('completed', 'd0')))
    const unsubscribe = new QueryObserver(client, documentListQueryOptions('p1')).subscribe(() => {})
    try {
      await vi.advanceTimersByTimeAsync(0)
      expect(listDocuments).toHaveBeenCalledTimes(1)
      vi.mocked(uploadDocument).mockResolvedValue(makeDoc({ id: 'd9' }))
      await upload(client)
      await vi.advanceTimersByTimeAsync(2000)
      expect(listDocuments).toHaveBeenCalledTimes(2)
    } finally {
      unsubscribe()
    }
  })

  it("leaves another patient's cached list untouched", async () => {
    const client = newClient()
    const other = list(row('completed', 'o1'))
    client.setQueryData(documentKeys.list('p2'), other)
    vi.mocked(uploadDocument).mockResolvedValue(makeDoc({ id: 'd9' }))
    await upload(client)
    expect(client.getQueryData(documentKeys.list('p2'))).toBe(other)
  })

  it('does not duplicate a row the list already contains', async () => {
    const client = newClient()
    const uploaded = makeDoc({ id: 'd9' })
    client.setQueryData(documentKeys.list('p1'), list(uploaded, row('completed', 'd0')))
    vi.mocked(uploadDocument).mockResolvedValue(uploaded)
    await upload(client)
    expect(client.getQueryData(documentKeys.list('p1'))).toEqual(list(uploaded, row('completed', 'd0')))
  })

  it('keeps the new row when a list fetch started before the upload resolves after it', async () => {
    const client = newClient()
    const existing = row('completed', 'd0')
    client.setQueryData(documentKeys.list('p1'), list(existing))
    let resolveList!: (v: ReturnType<typeof list>) => void
    vi.mocked(listDocuments).mockReturnValue(new Promise((r) => (resolveList = r)))
    const unsubscribe = new QueryObserver(client, documentListQueryOptions('p1')).subscribe(() => {})
    try {
      await vi.advanceTimersByTimeAsync(0)
      expect(listDocuments).toHaveBeenCalledTimes(1)
      const uploaded = makeDoc({ id: 'd9' })
      vi.mocked(uploadDocument).mockResolvedValue(uploaded)
      await upload(client)
      resolveList(list(existing)) // the stale response, without the new document
      await vi.advanceTimersByTimeAsync(0)
      expect(client.getQueryData(documentKeys.list('p1'))).toEqual({ items: [uploaded, existing], total: 2 })
    } finally {
      unsubscribe()
    }
  })
})
