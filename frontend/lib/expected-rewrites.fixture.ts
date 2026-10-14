// Literal copy of the beforeFiles array from next.config.mjs before it was derived from backend-routes.json.
export const expectedRewrites = (B: string, F: string) => [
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
]
