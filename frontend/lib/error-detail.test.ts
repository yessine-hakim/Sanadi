import { describe, expect, it } from 'vitest'
import { errorDetail } from './error-detail'

describe('errorDetail', () => {
  it('returns the detail of a JSON body', () => {
    const body = JSON.stringify({ detail: 'A day is already being regenerated.' })
    expect(errorDetail(new Error(body))).toBe('A day is already being regenerated.')
  })
  it('returns plain text unchanged', () => {
    expect(errorDetail(new Error('Bad gateway'))).toBe('Bad gateway')
  })
  it('falls back to the raw text when detail is not a string', () => {
    const body = JSON.stringify({ detail: ['x'] })
    expect(errorDetail(new Error(body))).toBe(body)
  })
  it('handles JSON that is not an object and non-Error values', () => {
    expect(errorDetail(new Error('null'))).toBe('null')
    expect(errorDetail('boom')).toBe('unknown error')
  })
})
