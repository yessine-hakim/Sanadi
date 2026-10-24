import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { getConsent, postConsent, type ConsentState } from '@/lib/consent-api'
import { consentKeys } from './keys'

export const consentQueryOptions = (userId: string) => ({
  queryKey: consentKeys.state(userId),
  queryFn: () => getConsent(),
})

export const updateConsentOptions = (client: QueryClient, userId: string, onChanged: () => Promise<void> | void) => ({
  mutationFn: (grants: Record<string, boolean>) => postConsent(grants),
  onSuccess: async (state: ConsentState) => {
    client.setQueryData(consentKeys.state(userId), state)
    await onChanged()
  },
})

export const useConsent = (userId: string) => useQuery(consentQueryOptions(userId))

export function useUpdateConsent(userId: string, onChanged: () => Promise<void> | void) {
  const client = useQueryClient()
  return useMutation(updateConsentOptions(client, userId, onChanged))
}
