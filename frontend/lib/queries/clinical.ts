import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { listClinicalCases, updateClinicalCase, type ClinicalCase } from '@/lib/clinical-cases-api'
import { clinicalKeys } from './keys'

export const caseActions = (status: ClinicalCase['status']) => ({
  markInReview: status === 'open',
  close: status !== 'closed',
})

export const casesQueryOptions = (doctorId: string) => ({
  queryKey: clinicalKeys.cases(doctorId),
  queryFn: listClinicalCases,
})

export const updateCaseOptions = (client: QueryClient, doctorId: string, onChanged?: () => void) => ({
  mutationFn: (v: { id: number; status: 'in_review' | 'closed'; note?: string }) =>
    updateClinicalCase(v.id, { status: v.status, note: v.note }),
  onSuccess: async () => {
    await client.invalidateQueries({ queryKey: clinicalKeys.cases(doctorId) })
    onChanged?.()
  },
})

export function useClinicalCases(doctorId: string) {
  return useQuery({ ...casesQueryOptions(doctorId), enabled: Boolean(doctorId) })
}

export function useUpdateClinicalCase(doctorId: string, onChanged?: () => void) {
  return useMutation(updateCaseOptions(useQueryClient(), doctorId, onChanged))
}
