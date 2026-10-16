import { infiniteQueryOptions, useInfiniteQuery } from '@tanstack/react-query'
import { listAccessEvents, type AccessEvent, type AccessEventList } from '@/lib/audit-api'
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

// A new event between page loads shifts the pages and repeats a row: keep the first copy of each id.
export function flattenAccessEvents(pages: AccessEventList[] | undefined): AccessEvent[] {
  const seen = new Set<number>()
  return (pages ?? []).flatMap((p) => p.items).filter((e) => !seen.has(e.id) && seen.add(e.id))
}

export function useAccessLog(patientId: string) {
  return useInfiniteQuery({ ...accessLogQueryOptions(patientId), enabled: Boolean(patientId) })
}
