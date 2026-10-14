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

// The proxy matcher only looks at the first path segment, so `/foo/bar/:path*` would exclude all of
// `/foo/*` from locale handling. Allowed only when the first segment is already locale-exempt.
function deepRouteOffenders(r: { django: { source: string }[]; fastapi: { source: string }[]; localeExempt: string[] }) {
  return [...r.django, ...r.fastapi]
    .map((x) => x.source)
    .filter((source) => {
      const literals = source.split('/').filter((s) => s && !s.startsWith(':'))
      return literals.length > 1 && !r.localeExempt.includes(`/${literals[0]}`)
    })
}

describe('matcher first-segment rule', () => {
  it('no route has more than one literal segment unless its first segment is locale-exempt', () => {
    expect(deepRouteOffenders(routes)).toEqual([])
  })

  it('reports a planted /foo/bar/:path* route', () => {
    const planted = { django: [{ source: '/foo/bar/:path*' }], fastapi: [], localeExempt: ['/api'] }
    expect(deepRouteOffenders(planted)).toEqual(['/foo/bar/:path*'])
  })
})
