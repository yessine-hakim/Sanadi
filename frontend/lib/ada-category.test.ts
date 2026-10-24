import { describe, expect, it } from 'vitest'
import {
  categoryTheme,
  describeEvidence,
  needsFastingContext,
  olderThanMonths,
  showsHba1cCaveat,
  tierStep,
  type AdaCategory,
} from './ada-category'

describe('categoryTheme', () => {
  const cases: [AdaCategory, string][] = [
    ['insufficient', 'muted'],
    ['normal', 'success'],
    ['prediabetes', 'warning'],
    ['diabetes_unconfirmed', 'danger'],
    ['diabetes_confirmed', 'danger'],
    ['known_diabetes', 'danger'],
  ]
  it.each(cases)('%s is %s', (category, tone) => {
    const theme = categoryTheme(category)
    expect(theme.tone).toBe(tone)
    expect(theme.labelKey).toBe(`ada.category.${category}`)
  })
})

describe('describeEvidence', () => {
  const band = (kind: string, value: number) => describeEvidence({ kind, value }).band
  it('HbA1c edges', () => {
    expect(band('hba1c', 5.6)).toBe('normal')
    expect(band('hba1c', 5.7)).toBe('prediabetes')
    expect(band('hba1c', 6.4)).toBe('prediabetes')
    expect(band('hba1c', 6.5)).toBe('diabetes')
  })
  it('FPG edges', () => {
    expect(band('fpg', 99)).toBe('normal')
    expect(band('fpg', 100)).toBe('prediabetes')
    expect(band('fpg', 125)).toBe('prediabetes')
    expect(band('fpg', 126)).toBe('diabetes')
  })
  it('2-hour OGTT edges', () => {
    expect(band('ogtt2h', 139)).toBe('normal')
    expect(band('ogtt2h', 140)).toBe('prediabetes')
    expect(band('ogtt2h', 199)).toBe('prediabetes')
    expect(band('ogtt2h', 200)).toBe('diabetes')
  })
  it('names the test and has no band for an unknown kind', () => {
    expect(describeEvidence({ kind: 'fpg', value: 90 }).kindKey).toBe('ada.kind.fpg')
    expect(describeEvidence({ kind: 'mystery', value: 1 })).toEqual({ kindKey: 'ada.kind.mystery', band: null })
  })
})

describe('showsHba1cCaveat', () => {
  const hba1c = { kind: 'hba1c' }
  const fpg = { kind: 'fpg' }
  it('is shown when the results disagree and an HbA1c is counted', () => {
    expect(showsHba1cCaveat({ discordant: true, counted: [hba1c, fpg] })).toBe(true)
  })
  it('is hidden when the results agree or no HbA1c is counted', () => {
    expect(showsHba1cCaveat({ discordant: false, counted: [hba1c, fpg] })).toBe(false)
    expect(showsHba1cCaveat({ discordant: true, counted: [fpg, { kind: 'ogtt2h' }] })).toBe(false)
  })
})

describe('needsFastingContext', () => {
  it('is true when a glucose is set and the context is unknown', () => {
    expect(needsFastingContext({ blood_glucose_level: 110, blood_glucose_context: 'unknown' })).toBe(true)
  })
  it('is false with a known context, no glucose, or a missing context', () => {
    expect(needsFastingContext({ blood_glucose_level: 110, blood_glucose_context: 'fasting' })).toBe(false)
    expect(needsFastingContext({ blood_glucose_level: null, blood_glucose_context: 'unknown' })).toBe(false)
    expect(needsFastingContext({ blood_glucose_level: 110 })).toBe(false)
  })
})

describe('olderThanMonths', () => {
  const now = new Date('2026-10-24T12:00:00Z')
  it('compares a calendar date against a month window', () => {
    expect(olderThanMonths('2026-07-01', 3, now)).toBe(true)
    expect(olderThanMonths('2026-08-01', 3, now)).toBe(false)
    expect(olderThanMonths('not a date', 3, now)).toBe(false)
  })
})

describe('tierStep', () => {
  it('maps the three tiers to ordered steps', () => {
    expect([tierStep('low'), tierStep('high'), tierStep('critical')]).toEqual([0, 1, 2])
  })
  it('treats an unknown tier as the lowest step', () => {
    expect(tierStep('whatever')).toBe(0)
  })
})
