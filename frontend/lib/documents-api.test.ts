import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getDocument, listDocuments, requestDocumentDownload, uploadDocument } from './documents-api'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const doc = { id: 'abc', patient_id: '7', original_filename: 'a.pdf', processing_status: 'pending' }

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

function requestedUrl(call = 0) {
  const input = fetchMock.mock.calls[call][0] as Request | string
  return new URL(typeof input === 'string' ? input : input.url)
}

describe('documents-api', () => {
  it('getDocument requests the detail URL and returns the parsed body', async () => {
    fetchMock.mockResolvedValue(json(doc))
    await expect(getDocument('abc')).resolves.toEqual(doc)
    expect(requestedUrl().pathname).toBe('/api/v1/documents/abc')
    expect((fetchMock.mock.calls[0][0] as Request).method).toBe('GET')
  })

  it('listDocuments sends only patient_id', async () => {
    fetchMock.mockResolvedValue(json({ items: [], total: 0 }))
    await listDocuments('7', 2, 50)
    const url = requestedUrl()
    expect(url.pathname).toBe('/api/v1/documents')
    expect([...url.searchParams.keys()]).toEqual(['patient_id'])
    expect(url.searchParams.get('patient_id')).toBe('7')
  })

  it('uploadDocument sends multipart patient_id and file and returns the 202 body', async () => {
    fetchMock.mockResolvedValue(json(doc, 202))
    const file = new File(['hello'], 'a.pdf', { type: 'application/pdf' })
    await expect(uploadDocument('7', file)).resolves.toEqual(doc)
    const request = (fetchMock.mock.calls[0][0] as Request).clone()
    expect(request.method).toBe('POST')
    expect(requestedUrl().pathname).toBe('/api/v1/documents')
    expect(request.headers.get('content-type')).toMatch(/^multipart\/form-data; boundary=/)
    const form = await request.formData()
    expect(form.get('patient_id')).toBe('7')
    const sent = form.get('file') as File
    expect(sent.name).toBe('a.pdf')
    expect(await sent.text()).toBe('hello')
  })

  it('a 409 on upload rejects with the raw body text', async () => {
    const body = JSON.stringify({ detail: 'duplicate' })
    fetchMock.mockResolvedValue(new Response(body, { status: 409, headers: { 'Content-Type': 'application/json' } }))
    await expect(uploadDocument('7', new File(['x'], 'a.pdf'))).rejects.toThrow(new Error(body))
  })

  it('requestDocumentDownload resolves a url result for a JSON response', async () => {
    fetchMock.mockResolvedValue(json({ url: 'https://files.test/a' }))
    await expect(requestDocumentDownload('abc')).resolves.toEqual({ kind: 'url', url: 'https://files.test/a' })
    expect(requestedUrl().pathname).toBe('/api/v1/documents/abc/download')
  })

  it('requestDocumentDownload resolves a blob with the Content-Disposition filename', async () => {
    fetchMock.mockResolvedValue(
      new Response('pdf-bytes', {
        status: 200,
        headers: { 'Content-Type': 'application/pdf', 'Content-Disposition': 'attachment; filename="lab report.pdf"' },
      }),
    )
    const result = await requestDocumentDownload('abc')
    expect(result.kind).toBe('blob')
    if (result.kind === 'blob') {
      expect(result.filename).toBe('lab report.pdf')
      expect(await result.blob.text()).toBe('pdf-bytes')
    }
  })
})
