import { describe, expect, it } from 'vitest'
import { passwordChecks } from './password-checks'

describe('passwordChecks', () => {
  it('flags each missing requirement', () => {
    expect(passwordChecks('abc', '')).toEqual({ length: false, uppercase: false, number: false, match: false, ok: false })
  })
  it('passes a strong matching password', () => {
    expect(passwordChecks('Abcdefg1', 'Abcdefg1')).toEqual({ length: true, uppercase: true, number: true, match: true, ok: true })
  })
  it('does not match an empty confirmation', () => expect(passwordChecks('', '').match).toBe(false))
  it('is not ok when the confirmation differs', () => expect(passwordChecks('Abcdefg1', 'Abcdefg2').ok).toBe(false))
})
