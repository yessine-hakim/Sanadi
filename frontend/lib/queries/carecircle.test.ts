import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import type { DoctorAppointment } from '@/lib/carecircle-api'
import { appointmentKeys } from './keys'
import { agendaGroups, updateDoctorAppointmentOptions } from './carecircle'

vi.mock('@/lib/carecircle-api', () => ({
  listDoctorAppointments: vi.fn(),
  updateDoctorAppointment: vi.fn(),
}))

const now = new Date('2026-10-29T10:00:00Z')
const appt = (id: number, starts_at: string, status: DoctorAppointment['status']) =>
  ({ id, starts_at, status }) as DoctorAppointment

describe('doctor agenda', () => {
  it('keys appointments by doctor', () => {
    expect(appointmentKeys.doctor('5')).toEqual(['appointments', 'doctor', '5'])
  })

  it('groups visits by what the doctor must do', () => {
    const { needsOutcome, upcoming, recent } = agendaGroups(
      [
        appt(1, '2026-10-29T11:00:00Z', 'scheduled'),
        appt(2, '2026-10-29T10:00:00Z', 'scheduled'),
        appt(3, '2026-10-29T10:01:00Z', 'scheduled'),
        appt(4, '2026-10-28T09:00:00Z', 'completed'),
        appt(5, '2026-10-29T09:00:00Z', 'no_show'),
        appt(6, '2026-10-27T09:00:00Z', 'cancelled'),
        appt(7, '2026-10-29T08:00:00Z', 'scheduled'),
      ],
      now,
    )
    expect(needsOutcome.map((a) => a.id)).toEqual([7, 2])
    expect(upcoming.map((a) => a.id)).toEqual([3, 1])
    expect(recent.map((a) => a.id)).toEqual([5, 4, 6])
  })

  it('invalidates the doctor list when an update settles with an error', async () => {
    // A 409 means the row is stale (already changed); it must be refetched.
    const client = new QueryClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    await updateDoctorAppointmentOptions(client, '5').onSettled()
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['appointments', 'doctor', '5'] })
  })
})
