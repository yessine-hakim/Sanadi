import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  addGlucose,
  deleteGlucose,
  getLabTrends,
  listGlucose,
  type GlucoseCreate,
  type GlucoseDays,
} from '@/lib/glucose-api'
import { glucoseKeys, labTrendKeys } from './keys'

// Not polled: readings change only when the patient logs or deletes one.
export const glucoseListQueryOptions = (patientId: string, days: GlucoseDays) => ({
  queryKey: glucoseKeys.list(patientId, days),
  queryFn: () => listGlucose(patientId, days),
})

export const labTrendsQueryOptions = (patientId: string) => ({
  queryKey: labTrendKeys.list(patientId),
  queryFn: () => getLabTrends(patientId),
})

// `all` is a prefix of every window's key, so one invalidation refreshes 7, 14 and 30 days.
const invalidateGlucose = (client: QueryClient, patientId: string) =>
  client.invalidateQueries({ queryKey: glucoseKeys.all(patientId) })

export const addGlucoseOptions = (client: QueryClient, patientId: string) => ({
  mutationFn: (body: GlucoseCreate) => addGlucose(body),
  onSuccess: () => invalidateGlucose(client, patientId),
})

export const deleteGlucoseOptions = (client: QueryClient, patientId: string) => ({
  mutationFn: (id: number) => deleteGlucose(id),
  onSuccess: () => invalidateGlucose(client, patientId),
})

export function useGlucose(patientId: string, days: GlucoseDays) {
  return useQuery({ ...glucoseListQueryOptions(patientId, days), enabled: Boolean(patientId) })
}

export function useLabTrends(patientId: string) {
  return useQuery({ ...labTrendsQueryOptions(patientId), enabled: Boolean(patientId) })
}

export function useAddGlucose(patientId: string) {
  return useMutation(addGlucoseOptions(useQueryClient(), patientId))
}

export function useDeleteGlucose(patientId: string) {
  return useMutation(deleteGlucoseOptions(useQueryClient(), patientId))
}
