import { describe, expect, it, vi } from 'vitest'
import { createDjangoClient, unwrap } from './client'

function mockFetch(response: Response) {
  const fn = vi.fn(async (_input: Request | string | URL, _init?: RequestInit) => response)
  return fn as unknown as typeof fetch & typeof fn
}

describe('typed Django client', () => {
  it('builds the URL, sends credentials and parses JSON', async () => {
    const fetchMock = mockFetch(
      new Response(JSON.stringify({ id: '1', username: 'u', email: '', role: 'patient', full_name: 'U', profile_picture: null }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const api = createDjangoClient({ baseUrl: 'http://api.test', fetch: fetchMock })
    const me = await unwrap(api.GET('/api/v1/users/me'))
    expect(me.role).toBe('patient')
    const request = fetchMock.mock.calls[0][0] as Request
    expect(request.url).toBe('http://api.test/api/v1/users/me')
    expect(request.credentials).toBe('include')
  })

  it('throws an Error whose message is the raw response body on a non-OK response', async () => {
    const body = JSON.stringify({ detail: 'A day is already being regenerated.' })
    const fetchMock = mockFetch(new Response(body, { status: 409, headers: { 'Content-Type': 'application/json' } }))
    const api = createDjangoClient({ baseUrl: 'http://api.test', fetch: fetchMock })
    await expect(unwrap(api.GET('/api/v1/users/me'))).rejects.toThrow(body)
  })

  it('throws the raw text for a non-JSON error body too', async () => {
    const fetchMock = mockFetch(new Response('Bad gateway', { status: 502 }))
    const api = createDjangoClient({ baseUrl: 'http://api.test', fetch: fetchMock })
    await expect(unwrap(api.GET('/api/v1/users/me'))).rejects.toThrow('Bad gateway')
  })
})
