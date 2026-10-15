import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  generateWellnessPlan,
  getWellnessPlan,
  getWellnessPlanById,
  regenerateWellnessDay,
  updateExerciseStatus,
  updateMealStatus,
} from './wellness-api'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const plan = { id: 5, status: 'pending', days: [] }

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

// The old module called fetch(url, init); the typed client calls fetch(Request). Read either shape.
async function sent(call = 0) {
  const [input, init] = fetchMock.mock.calls[call] as [Request | string, RequestInit | undefined]
  const request = typeof input === 'string' ? undefined : input
  const url = new URL(typeof input === 'string' ? input : input.url, 'http://localhost')
  const method = request?.method ?? init?.method ?? 'GET'
  const body = request ? await request.clone().text() : (init?.body as string | undefined)
  const contentType = request?.headers.get('content-type') ?? new Headers(init?.headers).get('content-type')
  return { url, method, contentType, body: body ? JSON.parse(body) : undefined }
}

describe('wellness-api', () => {
  it('generateWellnessPlan posts the options as JSON', async () => {
    fetchMock.mockResolvedValue(json(plan, 202))
    await expect(generateWellnessPlan({ cuisine: 'maghreb' })).resolves.toEqual(plan)
    const s = await sent()
    expect(s.url.pathname).toBe('/api/v1/nutrition/wellness-plan/generate')
    expect(s.method).toBe('POST')
    expect(s.contentType).toBe('application/json')
    expect(s.body).toEqual({ cuisine: 'maghreb' })
  })

  it('getWellnessPlanById requests the detail URL', async () => {
    fetchMock.mockResolvedValue(json(plan))
    await expect(getWellnessPlanById(5)).resolves.toEqual(plan)
    const s = await sent()
    expect(s.url.pathname).toBe('/api/v1/nutrition/wellness-plan/5')
    expect(s.method).toBe('GET')
  })

  it('getWellnessPlan passes patient_id and resolves null on a 404', async () => {
    fetchMock.mockResolvedValue(json({ detail: 'none' }, 404))
    await expect(getWellnessPlan('7')).resolves.toBeNull()
    const s = await sent()
    expect(s.url.pathname).toBe('/api/v1/nutrition/wellness-plan/current')
    expect(s.url.searchParams.get('patient_id')).toBe('7')
  })

  it('getWellnessPlan sends no query without a patient id', async () => {
    fetchMock.mockResolvedValue(json(plan))
    await expect(getWellnessPlan()).resolves.toEqual(plan)
    expect((await sent()).url.search).toBe('')
  })

  it('regenerateWellnessDay posts day_index', async () => {
    fetchMock.mockResolvedValue(json(plan, 202))
    await regenerateWellnessDay(5, 2)
    const s = await sent()
    expect(s.url.pathname).toBe('/api/v1/nutrition/wellness-plan/5/regenerate-day')
    expect(s.method).toBe('POST')
    expect(s.contentType).toBe('application/json')
    expect(s.body).toEqual({ day_index: 2 })
  })

  it('a 409 on regenerate rejects with the raw body text', async () => {
    const body = JSON.stringify({ detail: 'busy' })
    fetchMock.mockResolvedValue(new Response(body, { status: 409, headers: { 'Content-Type': 'application/json' } }))
    await expect(regenerateWellnessDay(5, 2)).rejects.toThrow(new Error(body))
  })

  it('updateMealStatus patches the meal status', async () => {
    fetchMock.mockResolvedValue(json({ id: 3, status: 'completed' }))
    await expect(updateMealStatus(3, 'completed')).resolves.toEqual({ id: 3, status: 'completed' })
    const s = await sent()
    expect(s.url.pathname).toBe('/api/v1/nutrition/meal/3/status')
    expect(s.method).toBe('PATCH')
    expect(s.contentType).toBe('application/json')
    expect(s.body).toEqual({ status: 'completed' })
  })

  it('updateExerciseStatus patches the exercise status', async () => {
    fetchMock.mockResolvedValue(json({ id: 4, status: 'skipped' }))
    await updateExerciseStatus(4, 'skipped')
    const s = await sent()
    expect(s.url.pathname).toBe('/api/v1/nutrition/exercise/4/status')
    expect(s.method).toBe('PATCH')
    expect(s.contentType).toBe('application/json')
    expect(s.body).toEqual({ status: 'skipped' })
  })
})
