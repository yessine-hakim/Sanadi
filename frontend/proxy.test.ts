import { readFileSync } from 'node:fs'
import { NextRequest, NextResponse } from 'next/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { matcherWords } from './lib/backend-routes'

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

  // The literal is a derived artifact of lib/backend-routes.json; this test is what keeps them in sync.
  it('excludes exactly the first segments listed in backend-routes.json', () => {
    const words = matcherWords()
    const expected = `/((?!_next|(?:${words.join('|')})(?:/|$)|.*\\\\..*).*)` // \\ so the printed text is paste-ready TS source
    const actual = (matcher.match(/\(\?:([^)]*)\)\(\?:\/\|\$\)/)?.[1] ?? '').split('|').sort()
    expect(
      actual,
      `backend-routes.json changed: set config.matcher in proxy.ts to\n  '${expected}'`,
    ).toEqual(words)
  })

  it.each([
    '/screening/x', '/api/v1/documents', '/health', '/admin/x', '/media/x', '/api/meal-photo',
    '/_next/static/x.js', '/_next/image', '/logo.png', '/models/avatar.glb',
  ])('excludes %s', (p) => expect(re.test(p)).toBe(false))

  it.each(['/', '/login', '/en/dashboard', '/screening-info', '/healthy', '/apiary'])('includes %s', (p) =>
    expect(re.test(p)).toBe(true),
  )
})
