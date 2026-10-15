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
    llm_refinement_status: 'pending',
    created_at: '2026-10-15T10:00:00Z',
    extracted_json: null,
    raw_ocr_text: '',
    error_message: '',
    ...overrides,
  } as MedicalDocumentRow
}

const row = (status: Status, id = 'd1') => makeDoc({ id, processing_status: status }) as MedicalDocumentListRow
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
    await vi.advanceTimersByTimeAsync(0)
    expect(listDocuments).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(2000)
    expect(listDocuments).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(20_000)
    expect(listDocuments).toHaveBeenCalledTimes(2)
    unsubscribe()
  })

  it('does not poll an empty list', async () => {
    const client = newClient()
    vi.mocked(listDocuments).mockResolvedValue(list())
    const unsubscribe = observe(client)
    await vi.advanceTimersByTimeAsync(20_000)
    expect(listDocuments).toHaveBeenCalledTimes(1)
    unsubscribe()
  })

  it('keeps polling after a failed fetch', async () => {
    const client = newClient()
    vi.mocked(listDocuments)
      .mockResolvedValueOnce(list(row('pending')))
      .mockRejectedValueOnce(new Error('500'))
      .mockResolvedValue(list(row('completed')))
    const unsubscribe = observe(client)
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(2000)
    expect(listDocuments).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(2000)
    expect(listDocuments).toHaveBeenCalledTimes(3)
    expect(client.getQueryData(documentKeys.list('p1'))).toEqual(list(row('completed')))
    await vi.advanceTimersByTimeAsync(20_000)
    expect(listDocuments).toHaveBeenCalledTimes(3)
    unsubscribe()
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
    await vi.advanceTimersByTimeAsync(0)
    expect(getDocument).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(2000)
    expect(getDocument).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(20_000)
    expect(getDocument).toHaveBeenCalledTimes(2)
    expect(client.getQueryData(documentKeys.detail('d1'))).toMatchObject({ processing_status: final })
    unsubscribe()
  })

  it('keeps polling after a failed fetch', async () => {
    const client = newClient()
    vi.mocked(getDocument)
      .mockResolvedValueOnce(makeDoc())
      .mockRejectedValueOnce(new Error('500'))
      .mockResolvedValue(makeDoc({ processing_status: 'completed' }))
    const unsubscribe = observe(client)
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(2000)
    expect(getDocument).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(2000)
    expect(getDocument).toHaveBeenCalledTimes(3)
    await vi.advanceTimersByTimeAsync(20_000)
    expect(getDocument).toHaveBeenCalledTimes(3)
    unsubscribe()
  })
})

describe('uploadDocumentOptions', () => {
  const file = new File(['x'], 'lab.pdf')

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
})
