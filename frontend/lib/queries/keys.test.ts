import { describe, expect, it } from 'vitest'
import { documentKeys, wellnessKeys } from './keys'

describe('query keys', () => {
  it('include the patient or resource id', () => {
    expect(documentKeys.list('7')).toEqual(['documents', 'list', '7'])
    expect(documentKeys.detail('abc')).toEqual(['documents', 'detail', 'abc'])
    expect(wellnessKeys.current('7')).toEqual(['wellness-plan', 'current', '7'])
    expect(wellnessKeys.detail(5)).toEqual(['wellness-plan', 'detail', 5])
  })

  it('differ between patients so one patient never reads another patient\'s cache', () => {
    expect(documentKeys.list('7')).not.toEqual(documentKeys.list('8'))
    expect(wellnessKeys.current('7')).not.toEqual(wellnessKeys.current('8'))
  })
})
