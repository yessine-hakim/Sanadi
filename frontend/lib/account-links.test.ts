import { describe, expect, it } from 'vitest'
import { errorCode, fieldError, readResetParams } from './account-links'

describe('readResetParams', () => {
  it('reads uid and token', () =>
    expect(readResetParams(new URLSearchParams('uid=Mw&token=abc-123'))).toEqual({ uid: 'Mw', token: 'abc-123' }))
  it.each(['', 'uid=Mw', 'token=abc', 'uid=&token=abc', 'uid=Mw&token='])('is null for "%s"', (q) =>
    expect(readResetParams(new URLSearchParams(q))).toBeNull(),
  )
})

describe('errorCode', () => {
  it('reads the code from the body', () => expect(errorCode(new Error('{"code":"invalid_link"}'))).toBe('invalid_link'))
  it('is null for other errors', () => {
    expect(errorCode(new Error('{"new_password":["weak"]}'))).toBeNull()
    expect(errorCode(new Error('Network down'))).toBeNull()
    expect(errorCode('x')).toBeNull()
  })
})

describe('fieldError', () => {
  it('reads the first message', () => expect(fieldError(new Error('{"new_password":["weak","x"]}'), 'new_password')).toBe('weak'))
  it('is null otherwise', () => expect(fieldError(new Error('{"code":"a"}'), 'new_password')).toBeNull())
})
