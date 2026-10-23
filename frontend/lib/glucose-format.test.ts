import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  fromDisplay,
  glucoseRange,
  importErrorKind,
  isFutureTime,
  loadUnit,
  parseReading,
  resolveMeasuredAt,
  saveUnit,
  toChartPoints,
  toDisplay,
  toLocalInputValue,
} from './glucose-format'

afterEach(() => vi.unstubAllGlobals())

describe('units', () => {
  it('converts mg/dL to mmol/L with one decimal', () => {
    expect(toDisplay(180, 'mmol')).toBe(10)
    expect(toDisplay(100, 'mmol')).toBe(5.6)
  })

  it('converts mmol/L to an integer mg/dL', () => {
    expect(fromDisplay(5.6, 'mmol')).toBe(101)
    expect(Number.isInteger(fromDisplay(7.3, 'mmol'))).toBe(true)
  })

  it('is the identity for mg/dL', () => {
    expect(toDisplay(123, 'mgdl')).toBe(123)
    expect(fromDisplay(123, 'mgdl')).toBe(123)
  })
})

describe('loadUnit / saveUnit', () => {
  it('defaults to mgdl when localStorage is unavailable', () => {
    expect(loadUnit()).toBe('mgdl')
  })

  it('defaults to mgdl when localStorage throws', () => {
    const boom = () => {
      throw new Error('blocked')
    }
    vi.stubGlobal('localStorage', { getItem: boom, setItem: boom })
    expect(loadUnit()).toBe('mgdl')
    expect(() => saveUnit('mmol')).not.toThrow()
  })

  it('round-trips and ignores unknown stored values', () => {
    const store = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
    })
    saveUnit('mmol')
    expect(loadUnit()).toBe('mmol')
    store.set('sanadi.glucose-unit', 'furlongs')
    expect(loadUnit()).toBe('mgdl')
  })
})

describe('toChartPoints', () => {
  const daily = [
    { date: '2026-10-20', mean: 180, min: 90, max: 270, count: 4 },
    { date: '2026-10-21', mean: 100, min: 72, max: 144, count: 2 },
  ]

  it('converts mean, min and max and keeps date and count', () => {
    expect(toChartPoints(daily, 'mmol')).toEqual([
      { date: '2026-10-20', mean: 10, min: 5, max: 15, count: 4 },
      { date: '2026-10-21', mean: 5.6, min: 4, max: 8, count: 2 },
    ])
  })

  it('leaves mg/dL values unchanged', () => {
    expect(toChartPoints(daily, 'mgdl')).toEqual(daily)
  })
})

describe('glucoseRange', () => {
  it('classifies on the summary cut-offs', () => {
    expect([53, 54, 69, 70, 180, 181, 250, 251].map(glucoseRange)).toEqual([
      'veryLow',
      'low',
      'low',
      'inRange',
      'inRange',
      'high',
      'high',
      'veryHigh',
    ])
  })
})

describe('parseReading', () => {
  it('converts to integer mg/dL', () => {
    expect(parseReading('110', 'mgdl')).toBe(110)
    expect(parseReading('5.6', 'mmol')).toBe(101)
    expect(parseReading(' 5,6 ', 'mmol')).toBe(101)
  })

  it('rejects empty, non-numeric and out-of-range input', () => {
    for (const raw of ['', '  ', 'abc', 'NaN', 'Infinity', '19', '601']) {
      expect(parseReading(raw, 'mgdl')).toBeNull()
    }
    expect(parseReading('1', 'mmol')).toBeNull()
    expect(parseReading('34', 'mmol')).toBeNull()
  })

  it('accepts the bounds', () => {
    expect(parseReading('20', 'mgdl')).toBe(20)
    expect(parseReading('600', 'mgdl')).toBe(600)
  })
})

describe('time helpers', () => {
  it('formats local time for datetime-local', () => {
    expect(toLocalInputValue(new Date(2026, 9, 5, 7, 3))).toBe('2026-10-05T07:03')
  })

  it('allows 5 minutes of slack and no more', () => {
    const now = new Date('2026-10-23T10:00:00Z')
    expect(isFutureTime(new Date('2026-10-23T10:05:00Z'), now)).toBe(false)
    expect(isFutureTime(new Date('2026-10-23T10:05:01Z'), now)).toBe(true)
  })
})

describe('resolveMeasuredAt', () => {
  const now = new Date('2026-10-23T10:00:00Z')

  it('uses the submit-time clock when the field is empty', () => {
    expect(resolveMeasuredAt('', false, now)).toBe(now)
  })

  it('parses a set local time', () => {
    expect(resolveMeasuredAt('2026-10-05T07:03', false, now)).toEqual(new Date(2026, 9, 5, 7, 3))
  })

  it('returns null for an invalid time', () => {
    expect(resolveMeasuredAt('not a time', false, now)).toBeNull()
  })

  it('returns null for a half-filled field, which the browser reports as an empty value', () => {
    expect(resolveMeasuredAt('', true, now)).toBeNull()
  })
})

describe('importErrorKind', () => {
  it('reads the detail code from a JSON body', () => {
    expect(importErrorKind(new Error('{"detail":"ambiguous_date_order"}'))).toBe('ambiguous_date_order')
    expect(importErrorKind(new Error('{"detail":"file_too_large"}'))).toBe('file_too_large')
    expect(importErrorKind(new Error('{"detail":"unreadable_csv"}'))).toBe('unreadable_csv')
  })

  it('reads a raw string body', () => {
    expect(importErrorKind(new Error('file_too_large'))).toBe('file_too_large')
  })

  it('maps anything else to other', () => {
    expect(importErrorKind('ambiguous_date_order')).toBe('other')
    expect(importErrorKind(null)).toBe('other')
    expect(importErrorKind(new Error('{"detail":"Not found."}'))).toBe('other')
    expect(importErrorKind(new Error('boom'))).toBe('other')
  })
})
