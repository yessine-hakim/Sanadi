import type { GlucoseDay } from '@/lib/glucose-api'

export type GlucoseUnit = 'mgdl' | 'mmol'

const MGDL_PER_MMOL = 18.016
const STORAGE_KEY = 'sanadi.glucose-unit'

export const toDisplay = (mgdl: number, unit: GlucoseUnit) =>
  unit === 'mmol' ? Math.round((mgdl / MGDL_PER_MMOL) * 10) / 10 : mgdl

export const fromDisplay = (value: number, unit: GlucoseUnit) =>
  unit === 'mmol' ? Math.round(value * MGDL_PER_MMOL) : Math.round(value)

// localStorage can be missing (SSR, tests) or throw (private windows): fall back to mg/dL.
export function loadUnit(): GlucoseUnit {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'mmol' ? 'mmol' : 'mgdl'
  } catch {
    return 'mgdl'
  }
}

export function saveUnit(unit: GlucoseUnit) {
  try {
    localStorage.setItem(STORAGE_KEY, unit)
  } catch {
    // the choice just does not persist
  }
}

export const toChartPoints = (daily: GlucoseDay[], unit: GlucoseUnit) =>
  daily.map((d) => ({
    ...d,
    mean: toDisplay(d.mean, unit),
    min: toDisplay(d.min, unit),
    max: toDisplay(d.max, unit),
  }))
