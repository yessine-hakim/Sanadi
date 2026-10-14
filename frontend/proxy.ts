import createMiddleware from 'next-intl/middleware'
import { routing } from './i18n/routing'
import { type NextRequest, NextResponse } from 'next/server'
import { isLocaleExempt } from './lib/backend-routes'

const intlMiddleware = createMiddleware(routing)

export default function proxy(request: NextRequest): NextResponse {
  // Backend-proxied routes (next.config.mjs rewrites) and app/api handlers must not get a locale prefix.
  if (isLocaleExempt(request.nextUrl.pathname)) {
    return NextResponse.next()
  }

  return intlMiddleware(request) as NextResponse
}

export const config = {
  // Must stay a static literal (Next analyses it at build time). Backend/api paths are excluded HERE so
  // they never enter proxy(): Next buffers and truncates proxied request bodies (e.g. multipart uploads)
  // above proxyClientMaxBodySize. The word list is derived from lib/backend-routes.json and kept in sync
  // by proxy.test.ts (which prints the exact string to paste when the JSON changes); the segment
  // boundary keeps look-alikes such as /screening-info and /healthy on locale handling.
  matcher: ['/((?!_next|(?:admin|agent|api|clinic|extraction|health|media|monitoring|nutrition|psychology|screening|wellness)(?:/|$)|.*\\..*).*)'],
}
