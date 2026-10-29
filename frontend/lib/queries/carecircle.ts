import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  listDoctorAppointments,
  updateDoctorAppointment,
  type DoctorAppointment,
  type DoctorAppointmentUpdate,
} from '@/lib/carecircle-api'
import { appointmentKeys } from './keys'

const startMs = (a: DoctorAppointment) => new Date(a.starts_at).getTime()

export function agendaGroups(items: DoctorAppointment[], now: Date) {
  const scheduled = items.filter((a) => a.status === 'scheduled').sort((a, b) => startMs(a) - startMs(b))
  return {
    needsOutcome: scheduled.filter((a) => startMs(a) <= now.getTime()),
    upcoming: scheduled.filter((a) => startMs(a) > now.getTime()),
    recent: items.filter((a) => a.status !== 'scheduled').sort((a, b) => startMs(b) - startMs(a)),
  }
}

export const doctorAppointmentsQueryOptions = (doctorId: string) => ({
  queryKey: appointmentKeys.doctor(doctorId),
  queryFn: listDoctorAppointments,
})

export const updateDoctorAppointmentOptions = (client: QueryClient, doctorId: string) => ({
  mutationFn: (v: { id: number; status: DoctorAppointmentUpdate['status'] }) =>
    updateDoctorAppointment(v.id, v.status),
  // On error too: a 409 means the row is stale (already changed, or the visit started).
  onSettled: () => client.invalidateQueries({ queryKey: appointmentKeys.doctor(doctorId) }),
})

export function useDoctorAppointments(doctorId: string) {
  return useQuery({ ...doctorAppointmentsQueryOptions(doctorId), enabled: Boolean(doctorId) })
}

export function useUpdateDoctorAppointment(doctorId: string) {
  return useMutation(updateDoctorAppointmentOptions(useQueryClient(), doctorId))
}
