'use client'

import { Bell } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useAuth } from '@/components/auth-context'
import { useNotificationPrefs, useUpdateNotificationPrefs } from '@/lib/queries/notifications'

export function NotificationsCard() {
  const t = useTranslations('settings.notifications')
  const { user } = useAuth()
  const userId = user?.id ?? ''
  const prefs = useNotificationPrefs(userId)
  const update = useUpdateNotificationPrefs(userId)
  if (!user) return null

  const hasEmail = !!prefs.data?.has_email
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Bell className="h-5 w-5" />
          {t('title')}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-start">
        <p className="text-sm text-muted-foreground">{t('description')}</p>
        <div className="flex items-center justify-between gap-3">
          <Label htmlFor="email-notifications">{t('emailLabel')}</Label>
          <Switch
            id="email-notifications"
            checked={!!prefs.data?.email_notifications}
            disabled={!prefs.data || !hasEmail || update.isPending}
            onCheckedChange={(v) => update.mutate({ email_notifications: v })}
          />
        </div>
        {prefs.data && !hasEmail && <p className="text-sm text-muted-foreground">{t('noEmail')}</p>}
        {user.role === 'doctor' && <p className="text-sm text-muted-foreground">{t('doctorNote')}</p>}
      </CardContent>
    </Card>
  )
}
