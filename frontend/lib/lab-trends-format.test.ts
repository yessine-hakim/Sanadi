import { describe, expect, it } from 'vitest'
import { analyteNameKey, directionKey, labDecimals, targetKey } from './lab-trends-format'

describe('labDecimals', () => {
  it('uses the precision each analyte is reported in', () => {
    expect(labDecimals('hba1c')).toBe(1)
    expect(labDecimals('glucose')).toBe(0)
    expect(labDecimals('ldl')).toBe(0)
    expect(labDecimals('egfr')).toBe(0)
    expect(labDecimals('creatinine')).toBe(2)
    expect(labDecimals('uacr')).toBe(1)
  })
  it('falls back to one decimal for an unknown analyte', () => {
    expect(labDecimals('new_thing')).toBe(1)
  })
})

describe('analyteNameKey', () => {
  it('maps a known analyte to its message key', () => {
    expect(analyteNameKey('total_cholesterol')).toBe('analytes.total_cholesterol')
  })
  it('returns null for an unknown analyte so the API label is used', () => {
    expect(analyteNameKey('new_thing')).toBeNull()
  })
})

describe('directionKey and targetKey', () => {
  it('maps values to message keys', () => {
    expect(directionKey('up')).toBe('direction.up')
    expect(directionKey('flat')).toBe('direction.flat')
    expect(targetKey('within')).toBe('target.within')
    expect(targetKey('below')).toBe('target.below')
  })
  it('returns null for null or unexpected values', () => {
    expect(directionKey(null)).toBeNull()
    expect(targetKey(null)).toBeNull()
    expect(targetKey('weird' as never)).toBeNull()
  })
})
