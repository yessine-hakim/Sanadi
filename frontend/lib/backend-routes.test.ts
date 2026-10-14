import { describe, expect, it } from 'vitest'
import routes from './backend-routes.json'
import { backendRewrites, isBackendPath, isLocaleExempt } from './backend-routes'

const urls = { backend: 'http://django:8000', fastapi: 'http://fastapi:8001' }

describe('backendRewrites', () => {
  // Literal copy of the beforeFiles array from next.config.mjs before it was derived from the JSON.
  it('matches the previously hard-coded rewrites exactly', () => {
    const B = urls.backend
    const F = urls.fastapi
    expect(backendRewrites(urls)).toEqual([
      { source: '/api/auth/:path*', destination: `${B}/api/auth/:path*/` },
      { source: '/api/v1/:path*', destination: `${B}/api/v1/:path*` },
      { source: '/admin/:path*', destination: `${B}/admin/:path*` },
      { source: '/media/:path*', destination: `${B}/media/:path*` },
      { source: '/screening/:path*', destination: `${F}/screening/:path*` },
      { source: '/nutrition/:path*', destination: `${F}/nutrition/:path*` },
      { source: '/psychology/:path*', destination: `${F}/psychology/:path*` },
      { source: '/clinic/:path*', destination: `${F}/clinic/:path*` },
      { source: '/monitoring/:path*', destination: `${F}/monitoring/:path*` },
      { source: '/extraction/:path*', destination: `${F}/extraction/:path*` },
      { source: '/wellness/:path*', destination: `${F}/wellness/:path*` },
      { source: '/agent/:path*', destination: `${F}/agent/:path*` },
      { source: '/health', destination: `${F}/health` },
    ])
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
