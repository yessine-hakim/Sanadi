import { errorDetail } from '@/lib/error-detail'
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

export const GLUCOSE_MIN_MGDL = 20
export const GLUCOSE_MAX_MGDL = 600
export const TARGET_LOW_MGDL = 70
export const TARGET_HIGH_MGDL = 180
// Same slack the backend allows for clock drift.
const FUTURE_SLACK_MS = 5 * 60 * 1000

export type GlucoseRange = 'veryLow' | 'low' | 'inRange' | 'high' | 'veryHigh'

// Cut-offs match the summary shares (<54, <70, 70-180, >180, >250).
export function glucoseRange(mgdl: number): GlucoseRange {
  if (mgdl < 54) return 'veryLow'
  if (mgdl < TARGET_LOW_MGDL) return 'low'
  if (mgdl <= TARGET_HIGH_MGDL) return 'inRange'
  if (mgdl <= 250) return 'high'
  return 'veryHigh'
}

/** Typed value in the display unit to integer mg/dL, or null when empty, not a number or outside 20-600. */
export function parseReading(raw: string, unit: GlucoseUnit): number | null {
  const text = raw.trim().replace(',', '.')
  if (!text) return null
  const value = Number(text)
  if (!Number.isFinite(value)) return null
  const mgdl = fromDisplay(value, unit)
  return mgdl >= GLUCOSE_MIN_MGDL && mgdl <= GLUCOSE_MAX_MGDL ? mgdl : null
}

/** Value for <input type="datetime-local"> in the browser's local time. */
export function toLocalInputValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export const isFutureTime = (when: Date, now: Date = new Date()) =>
  when.getTime() > now.getTime() + FUTURE_SLACK_MS

export const GLUCOSE_UNIT_LABEL: Record<GlucoseUnit, string> = { mgdl: 'mg/dL', mmol: 'mmol/L' }

/**
 * Time to save a reading with: an empty field means "now" (read at submit, not at mount); null when the text is not a date.
 * `badInput` is the input's validity.badInput: a half-filled datetime-local reports '' too, and must not mean "now".
 */
export function resolveMeasuredAt(input: string, badInput: boolean, now: Date = new Date()): Date | null {
  if (badInput) return null
  if (!input) return now
  const when = new Date(input)
  return Number.isNaN(when.getTime()) ? null : when
}

export type ImportErrorKind = 'ambiguous_date_order' | 'file_too_large' | 'unreadable_csv' | 'other'
const IMPORT_ERRORS: ImportErrorKind[] = ['ambiguous_date_order', 'file_too_large', 'unreadable_csv']

/** The backend's `detail` code for a failed CSV import (the client throws the raw body); anything unknown is 'other'. */
export function importErrorKind(err: unknown): ImportErrorKind {
  if (!(err instanceof Error)) return 'other'
  const detail = errorDetail(err).trim()
  return IMPORT_ERRORS.find((k) => k === detail) ?? 'other'
}
