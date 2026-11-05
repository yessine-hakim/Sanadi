import { describe, expect, it } from 'vitest'
import { shouldSyncLanguage } from './language-sync'

describe('shouldSyncLanguage', () => {
  it('syncs when the stored language differs', () => expect(shouldSyncLanguage('en', 'ar')).toBe(true))
  it('does not sync when equal', () => expect(shouldSyncLanguage('fr', 'fr')).toBe(false))
  it('does not sync before the prefs load', () => expect(shouldSyncLanguage(undefined, 'fr')).toBe(false))
  it('ignores an unknown locale', () => expect(shouldSyncLanguage('en', 'de')).toBe(false))
})
