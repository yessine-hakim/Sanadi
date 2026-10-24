import { describe, expect, it } from 'vitest'
import {
  cardState,
  categoryTheme,
  describeEvidence,
  evidenceHeadingKey,
  showsEvidenceBand,
  showsHba1cOldNote,
  needsFastingContext,
  needsProfileResave,
  olderThanMonths,
  showsHba1cCaveat,
  showsScreeningLine,
  showsUndatedNote,
  tierStep,
  type AdaCategory,
} from './ada-category'
import en from '../messages/en.json'
import fr from '../messages/fr.json'
import ar from '../messages/ar.json'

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
  it('names the test and uses the band the server computed', () => {
    // the server's rules are the only copy of the ADA cut-offs: no local table recomputes it from the value
    expect(describeEvidence({ kind: 'hba1c', band: 'prediabetes' })).toEqual({
      kindKey: 'kind.hba1c',
      band: 'prediabetes',
    })
    expect(describeEvidence({ kind: 'fpg', band: 'normal' }).kindKey).toBe('kind.fpg')
  })
  // the card translates kindKey inside `monitoring.ada`; a key that resolves nowhere renders a missing-message fallback
  it.each([
    ['en', en],
    ['fr', fr],
    ['ar', ar],
  ])('has a %s message for every evidence kind', (_locale, messages) => {
    for (const kind of ['hba1c', 'fpg', 'ogtt2h']) {
      const text = describeEvidence({ kind }).kindKey
        .split('.')
        .reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], messages.monitoring.ada)
      expect(typeof text).toBe('string')
    }
  })
  it('has no band when the server sent none', () => {
    expect(describeEvidence({ kind: 'mystery' })).toEqual({ kindKey: 'kind.mystery', band: null })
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

describe('showsScreeningLine', () => {
  const shows = (category: AdaCategory, suggested = true) => showsScreeningLine({ category, screening: { suggested } })
  it('is shown to a suggested patient without a diabetes-range result', () => {
    expect([shows('insufficient'), shows('normal'), shows('prediabetes')]).toEqual([true, true, true])
  })
  it('is hidden once a result is in the diabetes range or diabetes is known', () => {
    expect([shows('diabetes_unconfirmed'), shows('diabetes_confirmed'), shows('known_diabetes')]).toEqual([
      false,
      false,
      false,
    ])
  })
  it('is hidden when screening is not suggested', () => {
    expect(shows('normal', false)).toBe(false)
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

describe('showsUndatedNote', () => {
  const categories: AdaCategory[] = [
    'insufficient',
    'normal',
    'prediabetes',
    'diabetes_unconfirmed',
    'diabetes_confirmed',
    'known_diabetes',
  ]
  it.each(categories)('with undated results in %s', (category) => {
    expect(showsUndatedNote({ category, undated: true })).toBe(category === 'diabetes_unconfirmed')
  })
  it.each(categories)('without undated results in %s', (category) => {
    expect(showsUndatedNote({ category, undated: false })).toBe(false)
  })
})

describe('needsProfileResave', () => {
  it('follows the server flag for someone who can edit the profile', () => {
    expect(needsProfileResave({ undated_profile_values: true }, true)).toBe(true)
    expect(needsProfileResave({ undated_profile_values: false }, true)).toBe(false)
  })
  it('is false for a viewer who cannot edit the profile', () => {
    expect(needsProfileResave({ undated_profile_values: true }, false)).toBe(false)
    expect(needsProfileResave({ undated_profile_values: false }, false)).toBe(false)
  })
})

describe('cardState', () => {
  it.each([
    [true, 'boom', true, 'loading'],
    [false, 'boom', true, 'error'],
    [false, null, false, 'empty'],
    [false, null, true, 'ready'],
  ] as const)('loading=%s error=%s content=%s is %s', (loading, error, hasContent, expected) => {
    expect(cardState(loading, error, hasContent)).toBe(expected)
  })
})

describe('known diabetes presentation', () => {
  it('hides the band and uses the latest-values heading only for known_diabetes', () => {
    expect(showsEvidenceBand('known_diabetes')).toBe(false)
    expect(evidenceHeadingKey('known_diabetes')).toBe('latestValues')
    for (const c of ['insufficient', 'normal', 'prediabetes', 'diabetes_unconfirmed', 'diabetes_confirmed'] as const) {
      expect(showsEvidenceBand(c)).toBe(true)
      expect(evidenceHeadingKey(c)).toBe('evidence')
    }
  })
})

describe('showsHba1cOldNote', () => {
  const now = new Date('2026-10-24T12:00:00Z')
  it('flags only an HbA1c older than 3 months that is not an ignored profile value', () => {
    expect(showsHba1cOldNote({ kind: 'hba1c', on: '2026-06-01' }, false, now)).toBe(true)
    expect(showsHba1cOldNote({ kind: 'hba1c', on: '2026-06-01' }, true, now)).toBe(false)
    expect(showsHba1cOldNote({ kind: 'hba1c', on: '2026-09-01' }, false, now)).toBe(false)
    expect(showsHba1cOldNote({ kind: 'fpg', on: '2026-06-01' }, false, now)).toBe(false)
  })
})
