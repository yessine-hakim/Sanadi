import { afterEach, describe, expect, it, vi } from 'vitest'
import { fromDisplay, loadUnit, saveUnit, toChartPoints, toDisplay } from './glucose-format'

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
