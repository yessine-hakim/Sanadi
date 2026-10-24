import type { AuthUser } from '@/lib/auth'

export const CONSENT_REFUSED_EVENT = 'sanadi:consent-required'

export const missingConsent = (user: AuthUser | null): boolean =>
  !!user?.consent && !user.consent.required_ok

// Django and FastAPI word the 403 body differently; both contain this code, and the typed client puts the body in the message.
export const isConsentRefusal = (error: unknown): boolean =>
  String((error as Error)?.message ?? error).includes('consent_required')

/** For raw-fetch screens: a refusal body (object, text or Error) opens the consent gate and names the message key under `common`. */
export function consentRefusalMessage(body: unknown, role?: string): 'consentRefusedPatient' | 'consentRefusedOther' | null {
  const text = body instanceof Error ? body.message : typeof body === 'string' ? body : JSON.stringify(body ?? null)
  if (!text.includes('consent_required')) return null
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(CONSENT_REFUSED_EVENT))
  return role === 'patient' ? 'consentRefusedPatient' : 'consentRefusedOther'
}
