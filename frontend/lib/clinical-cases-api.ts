import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

export type ClinicalCase = components['schemas']['ClinicalCase']
export type ClinicalCaseList = components['schemas']['ClinicalCaseList']
export type ClinicalCaseUpdate = components['schemas']['ClinicalCaseUpdateRequest']

export const listClinicalCases = () => unwrap(djangoApi.GET('/api/v1/clinical/cases'))

export const updateClinicalCase = (id: number, body: ClinicalCaseUpdate) =>
  unwrap(djangoApi.PATCH('/api/v1/clinical/cases/{id}', { params: { path: { id } }, body }))
