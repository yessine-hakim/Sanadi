import { afterEach, expect, it, vi } from 'vitest'
import { expectedRewrites } from './lib/expected-rewrites.fixture'

afterEach(() => vi.unstubAllEnvs())

// Exercises the glue in next.config.mjs (JSON read + env defaults) end to end.
it('next.config.mjs rewrites equal the expected list with default env', async () => {
  vi.stubEnv('BACKEND_URL', '')
  vi.stubEnv('FASTAPI_URL', '')
  vi.resetModules()
  const { default: config } = await import('./next.config.mjs')
  const rewrites = await config.rewrites!()
  expect(rewrites).toEqual({
    beforeFiles: expectedRewrites('http://localhost:8000', 'http://localhost:8001'),
    afterFiles: [],
    fallback: [],
  })
})
