import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

const base = () => {
  const configured = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, '')
  if (configured) return configured
  if (typeof window !== 'undefined') return ''
  return 'http://localhost:8000'
}

const apiPrefix = () => process.env.NEXT_PUBLIC_API_PREFIX || '/api/v1'

export type ExtractedDocument = Record<string, unknown> & {
  medications?: MedicationExtractionRow[]
}

export type MedicationVerification = {
  status?: 'matched' | 'ambiguous' | 'unverified' | 'failed'
  rxcui?: string | null
  name_display?: string | null
  candidates?: Array<Record<string, unknown>>
  note?: string | null
}

export type MedicationExtractionRow = Record<string, unknown> & {
  name?: string
  dosage?: string | null
  frequency?: string | null
  duration?: string | null
  route?: string | null
  instructions?: string | null
  verification?: MedicationVerification
}

type Schemas = components['schemas']

// The schema leaves extracted_json untyped; ExtractedDocument describes it.
export type MedicalDocumentRow = Omit<Schemas['MedicalDocument'], 'extracted_json'> & {
  extracted_json: ExtractedDocument | null
}

// List rows omit the heavy fields until the detail fetch fills them in.
export type MedicalDocumentListRow = Schemas['MedicalDocumentList'] &
  Partial<Pick<MedicalDocumentRow, 'extracted_json' | 'raw_ocr_text' | 'error_message'>>

export const fetchCurrentUser = () => unwrap(djangoApi.GET('/api/v1/users/me'))

// page and pageSize are kept for callers; the backend ignores them.
export const listDocuments = (patientId: string, _page = 1, _pageSize = 20) =>
  unwrap(djangoApi.GET('/api/v1/documents', { params: { query: { patient_id: patientId } } }))

export const uploadDocument = (patientId: string, file: File) =>
  unwrap(
    djangoApi.POST('/api/v1/documents', {
      // The generated type models the binary file as a string; bodySerializer sends the real File.
      body: { patient_id: patientId, file: file as unknown as string },
      bodySerializer: (body) => {
        const fd = new FormData()
        fd.append('patient_id', body.patient_id)
        fd.append('file', file)
        return fd
      },
    }),
  ) as Promise<MedicalDocumentRow>

export const getDocument = (id: string) =>
  unwrap(djangoApi.GET('/api/v1/documents/{id}', { params: { path: { id } } })) as Promise<MedicalDocumentRow>

export type DocumentDownloadResult =
  | { kind: 'url'; url: string }
  | { kind: 'blob'; blob: Blob; filename: string }

// Raw fetch: the download response is JSON ({url}) or a blob, which the typed client cannot express.
export async function requestDocumentDownload(docId: string): Promise<DocumentDownloadResult> {
  const r = await fetch(`${base()}${apiPrefix()}/documents/${docId}/download`, {
    credentials: 'include',
  })
  const ct = r.headers.get('content-type') || ''
  if (ct.includes('application/json')) {
    const j = (await r.json().catch(() => ({}))) as { url?: string; detail?: string }
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Download failed')
    if (!j.url || typeof j.url !== 'string') throw new Error('No download URL returned')
    return { kind: 'url', url: j.url }
  }
  if (!r.ok) throw new Error(await r.text())
  const cd = r.headers.get('Content-Disposition') || ''
  const m = /filename\*?=(?:UTF-8''|")?([^";]+)/i.exec(cd)
  const filename = m ? decodeURIComponent(m[1].replace(/"/g, '')) : 'document'
  return { kind: 'blob', blob: await r.blob(), filename }
}
