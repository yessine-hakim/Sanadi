import { describe, expect, it } from 'vitest'
import { bannerState } from './verify-banner'

describe('bannerState', () => {
  it('is none without a user', () => expect(bannerState(null)).toBe('none'))
  it('is none when verified', () => expect(bannerState({ email: 'a@b.co', email_verified: true })).toBe('none'))
  it('asks to add an email when empty', () => expect(bannerState({ email: '', email_verified: false })).toBe('add'))
  it('asks to verify when only a pending address exists', () => expect(bannerState({ email: '', email_verified: false, pending_email: 'a@b.co' })).toBe('verify'))
  it('asks to verify an unverified email', () => expect(bannerState({ email: 'a@b.co', email_verified: false })).toBe('verify'))
})
