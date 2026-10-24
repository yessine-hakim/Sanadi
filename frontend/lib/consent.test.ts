import { describe, expect, it } from 'vitest'
import type { AuthUser } from '@/lib/auth'
import { isConsentRefusal, missingConsent } from './consent'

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
