import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

type Schemas = components['schemas']

export type GlucoseList = Schemas['GlucoseListResponse']
export type GlucoseReading = Schemas['GlucoseReading']
export type GlucoseDay = Schemas['GlucoseDay']
export type GlucoseSummary = Schemas['GlucoseSummary']
export type GlucoseCreate = Schemas['GlucoseCreateRequest']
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

export const getLabTrends = (patientId: string) =>
  unwrap(djangoApi.GET('/api/v1/lab-trends', { params: { query: { patient_id: patientId } } }))
