import { describe, expect, it } from 'vitest'
import { makeQueryClient } from './client'

describe('makeQueryClient', () => {
  it('matches the data-fetching behaviour the app has today', () => {
    const defaults = makeQueryClient().getDefaultOptions()
    expect(defaults.queries?.refetchOnWindowFocus).toBe(false)
    expect(defaults.queries?.retry).toBe(1)
    expect(defaults.queries?.staleTime).toBe(30_000)
    expect(defaults.mutations?.retry).toBe(false)
  })

  it('creates an independent client per call', () => {
    expect(makeQueryClient()).not.toBe(makeQueryClient())
  })
})
