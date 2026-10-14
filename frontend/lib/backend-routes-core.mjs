// Pure helpers over backend-routes.json. Plain .mjs (no fs, no TS) because next.config.mjs is
// loaded by Node before TypeScript compilation and proxy.ts is bundled: both import this file.

/** @typedef {{ source: string, destination?: string }} Route */
/** @typedef {{ django: Route[], fastapi: Route[], localeExempt: string[] }} Routes */

const inside = (prefix, pathname) => pathname === prefix || pathname.startsWith(`${prefix}/`)

/**
 * Next.js `beforeFiles` rewrites. Django routes use urls.backend, FastAPI routes urls.fastapi.
 * @param {Routes} routes
 * @param {{ backend: string, fastapi: string }} urls
 * @returns {{ source: string, destination: string }[]}
 */
export function backendRewrites(routes, urls) {
  const to = (base) => ({ source, destination = source }) => ({ source, destination: `${base}${destination}` })
  return [...routes.django.map(to(urls.backend)), ...routes.fastapi.map(to(urls.fastapi))]
}

/**
 * True when the path is served by Django/FastAPI via the rewrites (segment boundary, so /healthy is not).
 * @param {Routes} routes
 * @param {string} pathname
 */
export function isBackendPath(routes, pathname) {
  return [...routes.django, ...routes.fastapi].some(({ source }) => inside(source.replace(/\/:path\*$/, ''), pathname))
}

/**
 * True when the locale middleware must leave the path alone: backend paths plus Next's own
 * app/api route handlers (localePrefix is "always", so /api/x would otherwise redirect to /en/api/x).
 * @param {Routes} routes
 * @param {string} pathname
 */
export function isLocaleExempt(routes, pathname) {
  return isBackendPath(routes, pathname) || routes.localeExempt.some((p) => inside(p, pathname))
}
