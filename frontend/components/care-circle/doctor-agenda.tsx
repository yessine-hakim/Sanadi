'use client'

import { useTranslations } from 'next-intl'
import { useAuth } from '@/components/auth-context'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import type { DoctorAppointment } from '@/lib/carecircle-api'
import { agendaGroups, useDoctorAppointments, useUpdateDoctorAppointment } from '@/lib/queries/carecircle'
import { errorDetail } from '@/lib/error-detail'

export function DoctorAgenda() {
  const t = useTranslations('schedule.agenda')
  const { user } = useAuth()
  const doctorId = String(user?.id ?? '')
  const { data, isError } = useDoctorAppointments(doctorId)
  const update = useUpdateDoctorAppointment(doctorId)
  const { needsOutcome, upcoming, recent } = agendaGroups(data?.items ?? [], new Date())

  const cancel = (a: DoctorAppointment) => {
    if (window.confirm(t('cancelConfirm', { patient: a.patient_name }))) update.mutate({ id: a.id, status: 'cancelled' })
  }

  const row = (a: DoctorAppointment, actions?: React.ReactNode) => (
    <div key={a.id} className="space-y-2 rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <p className="font-medium">{a.patient_name}</p>
        <Badge variant="outline">{t(`status.${a.status}`)}</Badge>
      </div>
      <p className="text-sm text-muted-foreground">{a.title}</p>
      <p className="text-xs text-muted-foreground">
        {new Date(a.starts_at).toLocaleString()}
        {a.status === 'cancelled' && a.cancelled_by_name && ` • ${t('cancelledBy', { name: a.cancelled_by_name })}`}
      </p>
      {actions && <div className="flex gap-2">{actions}</div>}
    </div>
  )

  const section = (title: string, items: DoctorAppointment[], empty: string, actions?: (a: DoctorAppointment) => React.ReactNode) => (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {items.length === 0 && <p className="text-sm text-muted-foreground">{empty}</p>}
      {items.map((a) => row(a, actions?.(a)))}
    </div>
  )

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {isError && <p className="text-sm text-destructive">{t('loadError')}</p>}
        {section(t('needsOutcome'), needsOutcome, t('emptyNeedsOutcome'), (a) => (
          <>
            <Button size="sm" disabled={update.isPending} onClick={() => update.mutate({ id: a.id, status: 'completed' })}>
              {t('markCompleted')}
            </Button>
            <Button size="sm" variant="outline" disabled={update.isPending} onClick={() => update.mutate({ id: a.id, status: 'no_show' })}>
              {t('markNoShow')}
            </Button>
          </>
        ))}
        {section(t('upcoming'), upcoming, t('emptyUpcoming'), (a) => (
          <Button size="sm" variant="outline" disabled={update.isPending} onClick={() => cancel(a)}>
            {t('cancelVisit')}
          </Button>
        ))}
        {section(t('recent'), recent, t('emptyRecent'))}
        {update.isError && <p className="text-sm text-destructive">{errorDetail(update.error)}</p>}
      </CardContent>
    </Card>
  )
}
