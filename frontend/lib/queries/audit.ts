import { infiniteQueryOptions, useInfiniteQuery } from '@tanstack/react-query'
import { listAccessEvents } from '@/lib/audit-api'
import { auditKeys } from './keys'

// The log is not polled: it only changes when someone else touches the patient's data.
export const accessLogQueryOptions = (patientId: string) =>
  infiniteQueryOptions({
    queryKey: auditKeys.access(patientId),
    queryFn: ({ pageParam }) => listAccessEvents(pageParam),
    initialPageParam: 1,
    getNextPageParam: (_last, pages, lastPageParam) =>
      pages.reduce((n, p) => n + p.items.length, 0) < pages[pages.length - 1].total ? lastPageParam + 1 : undefined,
  })

export function useAccessLog(patientId: string) {
  return useInfiniteQuery({ ...accessLogQueryOptions(patientId), enabled: Boolean(patientId) })
}
