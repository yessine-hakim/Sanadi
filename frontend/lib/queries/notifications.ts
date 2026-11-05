import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  getNotificationPrefs,
  patchNotificationPrefs,
  type NotificationPrefs,
} from '@/lib/notifications-api'
import { notificationKeys } from './keys'

export const notificationPrefsQueryOptions = (userId: string) => ({
  queryKey: notificationKeys.prefs(userId),
  queryFn: () => getNotificationPrefs(),
})

export const updateNotificationPrefsOptions = (client: QueryClient, userId: string) => ({
  mutationFn: (body: Parameters<typeof patchNotificationPrefs>[0]) => patchNotificationPrefs(body),
  onSuccess: (prefs: NotificationPrefs) => {
    client.setQueryData(notificationKeys.prefs(userId), prefs)
  },
})

export const useNotificationPrefs = (userId: string) =>
  useQuery({ ...notificationPrefsQueryOptions(userId), enabled: !!userId })

export function useUpdateNotificationPrefs(userId: string) {
  const client = useQueryClient()
  return useMutation(updateNotificationPrefsOptions(client, userId))
}
