import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { patchNotificationPrefs } from '@/lib/notifications-api'
import { notificationKeys } from './keys'
import { updateNotificationPrefsOptions } from './notifications'

vi.mock('@/lib/notifications-api', () => ({ getNotificationPrefs: vi.fn(), patchNotificationPrefs: vi.fn() }))

describe('notificationKeys', () => {
  it('includes the user id', () => expect(notificationKeys.prefs('7')).toEqual(['notification-prefs', '7']))
})

describe('updateNotificationPrefsOptions', () => {
  it('stores the server reply in the cache', async () => {
    const client = new QueryClient()
    const reply = { email_notifications: false, preferred_language: 'fr' as const, has_email: true }
    vi.mocked(patchNotificationPrefs).mockResolvedValue(reply)
    const opts = updateNotificationPrefsOptions(client, '7')
    await opts.mutationFn({ email_notifications: false })
    expect(patchNotificationPrefs).toHaveBeenCalledWith({ email_notifications: false })
    opts.onSuccess(reply)
    expect(client.getQueryData(notificationKeys.prefs('7'))).toEqual(reply)
  })
})
