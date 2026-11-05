import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { speakPsychologyReply } from './psychology-api'

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

describe('speakPsychologyReply', () => {
  it('posts JSON and returns the audio blob', async () => {
    fetchMock.mockResolvedValue(new Response(new Uint8Array([1, 2, 3]), { status: 200, headers: { 'Content-Type': 'audio/wav' } }))
    const blob = await speakPsychologyReply('salam', 'darija', 'male')
    expect(blob).toBeInstanceOf(Blob)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url.endsWith('/psychology/voice/speak')).toBe(true)
    expect(init.method).toBe('POST')
    expect(init.credentials).toBe('include')
    expect(JSON.parse(init.body as string)).toEqual({ text: 'salam', language: 'darija', voice_gender: 'male' })
  })

  it('rejects on a 403', async () => {
    fetchMock.mockResolvedValue(new Response('{"detail":"consent_required"}', { status: 403 }))
    await expect(speakPsychologyReply('hi', 'en', 'female')).rejects.toThrow()
  })
})
