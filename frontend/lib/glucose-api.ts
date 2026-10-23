import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

type Schemas = components['schemas']

export type GlucoseList = Schemas['GlucoseListResponse']
export type GlucoseReading = Schemas['GlucoseReading']
export type GlucoseDay = Schemas['GlucoseDay']
export type GlucoseSummary = Schemas['GlucoseSummary']
export type GlucoseCreate = Schemas['GlucoseCreateRequest']
export type GlucoseImportResult = Schemas['GlucoseImportResult']
export type DateOrder = 'dmy' | 'mdy'
export type LabTrends = Schemas['LabTrendsResponse']
export type LabAnalyte = Schemas['LabAnalyte']

// The windows the backend accepts.
export type GlucoseDays = 7 | 14 | 30

export const listGlucose = (patientId: string, days: GlucoseDays) =>
  unwrap(djangoApi.GET('/api/v1/glucose', { params: { query: { patient_id: patientId, days } } }))

export const addGlucose = (body: GlucoseCreate) => unwrap(djangoApi.POST('/api/v1/glucose', { body }))

// 204 has no body, so no unwrap.
export const deleteGlucose = async (id: number): Promise<void> => {
  await djangoApi.DELETE('/api/v1/glucose/{id}', { params: { path: { id } } })
}

// date_order is sent only when the caller has it: the backend asks for it (ambiguous_date_order) instead of guessing.
export const importGlucoseCsv = (file: File, dateOrder?: DateOrder) =>
  unwrap(
    djangoApi.POST('/api/v1/glucose/import', {
      // The generated type models the binary file as a string; bodySerializer sends the real File.
      body: { file: file as unknown as string },
      bodySerializer: () => {
        const fd = new FormData()
        fd.append('file', file)
        if (dateOrder) fd.append('date_order', dateOrder)
        return fd
      },
    }),
  )

// 204 has no body, so no unwrap; a non-2xx still rejects (the client middleware throws).
export const undoGlucoseImport = async (batch: string): Promise<void> => {
  await djangoApi.DELETE('/api/v1/glucose/import/{batch}', { params: { path: { batch } } })
}

export const getLabTrends = (patientId: string) =>
  unwrap(djangoApi.GET('/api/v1/lab-trends', { params: { query: { patient_id: patientId } } }))
