import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

export type NotificationPrefs = components['schemas']['NotificationPreferences']

export const getNotificationPrefs = () => unwrap(djangoApi.GET('/api/v1/me/notifications'))

export const patchNotificationPrefs = (body: components['schemas']['NotificationPreferencesRequest']) =>
  unwrap(djangoApi.PATCH('/api/v1/me/notifications', { body }))
