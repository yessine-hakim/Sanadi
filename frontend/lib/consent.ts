import type { AuthUser } from '@/lib/auth'

export const CONSENT_REFUSED_EVENT = 'sanadi:consent-required'

export const missingConsent = (user: AuthUser | null): boolean =>
  !!user?.consent && !user.consent.required_ok

// Django and FastAPI word the 403 body differently; both contain this code, and the typed client puts the body in the message.
export const isConsentRefusal = (error: unknown): boolean =>
  String((error as Error)?.message ?? error).includes('consent_required')
