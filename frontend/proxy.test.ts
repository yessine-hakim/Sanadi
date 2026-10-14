import { readFileSync } from 'node:fs'
import { NextRequest, NextResponse } from 'next/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import routes from './lib/backend-routes.json'

const intl = vi.hoisted(() => vi.fn())
vi.mock('next-intl/middleware', () => ({ default: () => intl }))

import proxy, { config } from './proxy'

const req = (path: string) => new NextRequest(`http://localhost:3000${path}`)

beforeEach(() => {
  intl.mockReset()
  intl.mockReturnValue(NextResponse.redirect('http://localhost:3000/en'))
})

describe('proxy', () => {
  it.each(['/screening/x', '/api/v1/foo', '/health', '/api/meal-photo'])('%s skips the intl middleware', (p) => {
    const res = proxy(req(p))
    expect(intl).not.toHaveBeenCalled()
    expect(res.headers.get('x-middleware-next')).toBe('1')
  })

  it.each(['/', '/login', '/dashboard', '/en/dashboard', '/screening-info', '/apiary', '/healthy'])(
    '%s goes through the intl middleware',
    (p) => {
      proxy(req(p))
      expect(intl).toHaveBeenCalledTimes(1)
    },
  )
})

describe('config.matcher', () => {
  const [matcher] = config.matcher
  const re = new RegExp(`^${matcher}$`)

  it('is one static literal in proxy.ts (Next reads it at build time)', () => {
    expect(config.matcher).toHaveLength(1)
    expect(readFileSync(new URL('./proxy.ts', import.meta.url), 'utf8')).toMatch(/matcher: \['[^']*'\]/)
  })

  it('carries no copy of the backend prefixes', () => {
    const words = [...routes.django, ...routes.fastapi, ...routes.localeExempt.map((source) => ({ source }))].map(
      ({ source }) => source.replace(/\/:path\*$/, '').replace(/^\//, ''),
    )
    for (const w of words) expect(matcher).not.toContain(w)
  })

  it.each(['/_next/static/a.js', '/_next/image', '/logo.png', '/favicon.ico', '/models/avatar.glb'])('excludes %s', (p) =>
    expect(re.test(p)).toBe(false),
  )
  it.each(['/', '/login', '/en/dashboard', '/screening-info', '/healthy'])('includes %s', (p) =>
    expect(re.test(p)).toBe(true),
  )
})
