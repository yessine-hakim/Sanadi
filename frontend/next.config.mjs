import { readFileSync } from 'node:fs'
import createNextIntlPlugin from 'next-intl/plugin'
import { backendRewrites } from './lib/backend-routes-core.mjs'

const withNextIntl = createNextIntlPlugin('./i18n/request.ts')

// Server-only vars (no NEXT_PUBLIC prefix) — never exposed to the browser
const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000'
const FASTAPI_URL = process.env.FASTAPI_URL || 'http://localhost:8001'

// Single source of truth for the proxied prefixes (also used by proxy.ts).
const routes = JSON.parse(readFileSync(new URL('./lib/backend-routes.json', import.meta.url), 'utf8'))

/** @type {import('next').NextConfig} */
const nextConfig = {
  experimental: {
    preloadEntriesOnStart: true,
    optimizePackageImports: ['lucide-react', 'date-fns'],
  },
  allowedDevOrigins: ['172.19.32.1'],
  images: {
    unoptimized: true,
  },
  skipTrailingSlashRedirect: true,
  async rewrites() {
    return {
      // beforeFiles runs BEFORE the filesystem check, so app/api/ route
      // handlers don't shadow the proxy rewrites for Django/FastAPI paths.
      // Django /api/auth keeps a trailing slash so Django APPEND_SLASH doesn't
      // 301-redirect (Vercel's :path* strips the trailing /); see lib/backend-routes.json.
      beforeFiles: backendRewrites(routes, { backend: BACKEND_URL, fastapi: FASTAPI_URL }),
      afterFiles: [],
      fallback: [],
    }
  },
}

export default withNextIntl(nextConfig)
