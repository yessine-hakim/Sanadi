'use client'

import { Loader2, ShieldCheck } from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { useAuth } from '@/components/auth-context'
import { errorDetail } from '@/lib/error-detail'
import { flattenAccessEvents, useAccessLog } from '@/lib/queries/audit'

export function AccessLogCard() {
  const { user } = useAuth()
  const isPatient = user?.role === 'patient'
  const log = useAccessLog(isPatient ? user.id : '')

  if (!isPatient) return null

  const events = flattenAccessEvents(log.data?.pages)

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldCheck className="h-5 w-5" />
          Who accessed my data
        </CardTitle>
        <CardDescription>
          Every time a doctor, caregiver or admin looks at or changes your records, and every attempt that was refused.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {log.isPending && !log.error && <Skeleton className="h-24 w-full" />}
        {log.error && (
          <div className="flex items-center gap-3">
            <p className="text-sm text-destructive">{errorDetail(log.error)}</p>
            <Button type="button" variant="outline" size="sm" onClick={() => void log.refetch()}>
              Try again
            </Button>
          </div>
        )}
        {log.data && events.length === 0 && (
          <p className="text-sm text-muted-foreground">No one else has accessed your data.</p>
        )}
        {events.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="sr-only">Who accessed my data</caption>
              <thead>
                <tr className="border-b border-border text-start text-muted-foreground">
                  <th scope="col" className="py-2 pe-4 text-start font-medium">When</th>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">Who</th>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">What</th>
                  <th scope="col" className="py-2 text-start font-medium">Outcome</th>
                </tr>
              </thead>
              <tbody>
                {events.map((e) => (
                  <tr key={e.id} className="border-b border-border last:border-0">
                    <td className="py-2 pe-4 whitespace-nowrap">{new Date(e.occurred_at).toLocaleString()}</td>
                    <td className="py-2 pe-4">
                      <span className="me-2">{e.actor_name}</span>
                      <Badge variant="outline">{e.actor_role}</Badge>
                    </td>
                    <td className="py-2 pe-4">
                      {e.action} · {e.resource_label}
                    </td>
                    <td className="py-2">
                      <Badge variant={e.outcome === 'denied' ? 'destructive' : 'secondary'}>
                        {e.outcome === 'denied' ? 'Denied' : 'Allowed'}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {log.hasNextPage && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={log.isFetchingNextPage}
            onClick={() => void log.fetchNextPage()}
          >
            {log.isFetchingNextPage && <Loader2 className="h-4 w-4 animate-spin" />}
            <span className={log.isFetchingNextPage ? 'ms-2' : undefined}>Load more</span>
          </Button>
        )}
      </CardContent>
    </Card>
  )
}
