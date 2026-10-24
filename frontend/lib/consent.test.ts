import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AuthUser } from '@/lib/auth'
import { CONSENT_REFUSED_EVENT, consentRefusalMessage, isConsentRefusal, missingConsent } from './consent'

const user = (consent?: AuthUser['consent']) => ({ role: 'patient', consent }) as AuthUser

describe('missingConsent', () => {
  it('is false without a user or a consent field', () => {
    expect(missingConsent(null)).toBe(false)
    expect(missingConsent(user())).toBe(false)
    expect(missingConsent(user(null))).toBe(false)
  })
  it('follows required_ok', () => {
    const c = { camera: false, voice: false, version: '1' }
    expect(missingConsent(user({ ...c, required_ok: true }))).toBe(false)
    expect(missingConsent(user({ ...c, required_ok: false }))).toBe(true)
  })
})

describe('isConsentRefusal', () => {
  it('matches a typed-client error carrying either backend body', () => {
    expect(isConsentRefusal(new Error('{"detail":"consent_required","missing":["ai_processing"]}'))).toBe(true)
    expect(isConsentRefusal(new Error('{"detail":{"code":"consent_required","missing":[]}}'))).toBe(true)
  })
  it('ignores other errors', () => {
    expect(isConsentRefusal(new Error('{"detail":"nope"}'))).toBe(false)
    expect(isConsentRefusal(undefined)).toBe(false)
  })
})

describe('consentRefusalMessage', () => {
  afterEach(() => vi.unstubAllGlobals())
  const django = { detail: 'consent_required', missing: ['ai_processing'] }
  const fastapi = { detail: { code: 'consent_required', missing: ['camera'] } }

  it('maps a refusal body, its text or an Error carrying it to a role key and dispatches', () => {
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { dispatchEvent })
    expect(consentRefusalMessage(django, 'patient')).toBe('consentRefusedPatient')
    expect(consentRefusalMessage(fastapi, 'doctor')).toBe('consentRefusedOther')
    expect(consentRefusalMessage(JSON.stringify(fastapi))).toBe('consentRefusedOther')
    expect(consentRefusalMessage(new Error(JSON.stringify(django)), 'patient')).toBe('consentRefusedPatient')
    expect(dispatchEvent).toHaveBeenCalledTimes(4)
    expect(dispatchEvent.mock.calls[0][0].type).toBe(CONSENT_REFUSED_EVENT)
  })
  it('returns null and stays quiet for other bodies', () => {
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { dispatchEvent })
    for (const body of [{ detail: 'nope' }, { detail: [{ msg: 'x' }] }, 'Server error', undefined, null, new Error('x')]) {
      expect(consentRefusalMessage(body, 'patient')).toBeNull()
    }
    expect(dispatchEvent).not.toHaveBeenCalled()
  })
  it('does not touch window during SSR', () => {
    expect(typeof window).toBe('undefined')
    expect(consentRefusalMessage(django, 'patient')).toBe('consentRefusedPatient')
  })
})
