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
  // Must stay a static literal (Next analyses it at build time): skip only _next internals and
  // paths with a file extension. Backend paths are skipped in proxy() from the shared route list.
  matcher: ['/((?!_next|.*\\..*).*)'],
}
