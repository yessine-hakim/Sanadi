import { describe, expect, it } from 'vitest'
import routes from './backend-routes.json'
import { expectedRewrites } from './expected-rewrites.fixture'
import { backendRewrites, isBackendPath, isLocaleExempt } from './backend-routes'

const urls = { backend: 'http://django:8000', fastapi: 'http://fastapi:8001' }

describe('backendRewrites', () => {
  it('matches the previously hard-coded rewrites exactly', () => {
    expect(backendRewrites(urls)).toEqual(expectedRewrites(urls.backend, urls.fastapi))
  })

  it('has no duplicate sources', () => {
    const sources = backendRewrites(urls).map((r) => r.source)
    expect(new Set(sources).size).toBe(sources.length)
  })
})

describe('isBackendPath', () => {
  it.each(['/screening/x', '/screening', '/api/v1/foo', '/api/auth/login', '/admin', '/media/a/b.png', '/health', '/health/deep'])(
    '%s is a backend path',
    (p) => expect(isBackendPath(p)).toBe(true),
  )

  it.each(['/', '/login', '/en/dashboard', '/screening-info', '/apiary', '/healthy', '/api', '/api/meal-photo', '/api/authx'])(
    '%s is not a backend path',
    (p) => expect(isBackendPath(p)).toBe(false),
  )

  it('every listed prefix is detected', () => {
    for (const { source } of [...routes.django, ...routes.fastapi]) {
      expect(isBackendPath(source.replace(':path*', 'x'))).toBe(true)
    }
  })
})

describe('isLocaleExempt', () => {
  it.each(['/health', '/api/meal-photo', '/api', '/api/exercise-gif'])('%s skips the locale middleware', (p) =>
    expect(isLocaleExempt(p)).toBe(true),
  )
  it.each(['/', '/login', '/screening-info', '/healthy', '/apiary'])('%s gets locale handling', (p) =>
    expect(isLocaleExempt(p)).toBe(false),
  )
})
