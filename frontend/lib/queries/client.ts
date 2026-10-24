import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query'
import { CONSENT_REFUSED_EVENT, isConsentRefusal } from '@/lib/consent'

// A 403 consent_required from any call tells the auth provider to re-read the user, which sends the gate to /consent.
const onError = (error: unknown) => {
  if (typeof window !== 'undefined' && isConsentRefusal(error)) window.dispatchEvent(new Event(CONSENT_REFUSED_EVENT))
}

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    queryCache: new QueryCache({ onError }),
    mutationCache: new MutationCache({ onError }),
    defaultOptions: {
      queries: { refetchOnWindowFocus: false, retry: 1, staleTime: 30_000 },
      mutations: { retry: false },
    },
  })
}
