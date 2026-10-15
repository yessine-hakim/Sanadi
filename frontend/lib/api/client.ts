import createClient, { type Middleware } from 'openapi-fetch'
import { getApiUrls } from '@/lib/auth'
import type { paths as DjangoPaths } from './django'
import type { paths as FastapiPaths } from './fastapi'

export type ApiClientOptions = { baseUrl?: string; fetch?: typeof fetch }

// Error contract: a non-OK response rejects with the raw body text, as the hand-written modules did.
const throwRawBody: Middleware = {
  async onResponse({ response }) {
    if (!response.ok) throw new Error(await response.clone().text())
  },
}

// No refresh-on-401: fetchWithAuthRefresh re-sends its input, which a consumed Request body cannot survive.
function build<P extends object>(baseUrl: string, opts: ApiClientOptions) {
  const client = createClient<P>({
    baseUrl,
    fetch: opts.fetch ?? ((request) => fetch(request)),
    credentials: 'include',
  })
  client.use(throwRawBody)
  return client
}

const djangoBase = () => {
  const configured = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, '')
  if (configured) return configured
  if (typeof window !== 'undefined') return ''
  return 'http://localhost:8000'
}

export function createDjangoClient(opts: ApiClientOptions = {}) {
  return build<DjangoPaths>(opts.baseUrl ?? djangoBase(), opts)
}

export function createFastapiClient(opts: ApiClientOptions = {}) {
  return build<FastapiPaths>(opts.baseUrl ?? getApiUrls().fastapi, opts)
}

export const djangoApi = createDjangoClient()
export const fastapiApi = createFastapiClient()

/** Returns the parsed body of a typed call; non-OK responses already threw, so a missing body is a contract break. */
export async function unwrap<T>(result: Promise<{ data?: T; response: Response }>): Promise<T> {
  const { data } = await result
  if (data === undefined) throw new Error('Empty response body')
  return data
}
