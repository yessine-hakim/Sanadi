import routes from './backend-routes.json'
import * as impl from './backend-routes-core.mjs'

// Typed bindings of the shared route list; the logic lives once in backend-routes-core.mjs (own name: Vite would resolve ./backend-routes to the .mjs first).
export const backendRewrites = (urls: { backend: string; fastapi: string }) => impl.backendRewrites(routes, urls)
export const isBackendPath = (pathname: string): boolean => impl.isBackendPath(routes, pathname)
export const isLocaleExempt = (pathname: string): boolean => impl.isLocaleExempt(routes, pathname)
export const matcherWords = (): string[] => impl.matcherWords(routes)
