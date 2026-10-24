import { QueryClient } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { postConsent } from '@/lib/consent-api'
import { CONSENT_REFUSED_EVENT } from '@/lib/consent'
import { makeQueryClient } from './client'
import { consentKeys } from './keys'
import { updateConsentOptions } from './consent'

vi.mock('@/lib/consent-api', () => ({ getConsent: vi.fn(), postConsent: vi.fn() }))

afterEach(() => vi.unstubAllGlobals())

describe('consentKeys', () => {
  it('includes the user id', () => {
    expect(consentKeys.state('7')).toContain('7')
    expect(consentKeys.state('7')).not.toEqual(consentKeys.state('8'))
  })
})

describe('updateConsentOptions', () => {
  it('writes the state cache then calls onChanged', async () => {
    const client = new QueryClient()
    const onChanged = vi.fn()
    const state = { version: '1', required_ok: true, kinds: {}, history: [] }
    vi.mocked(postConsent).mockResolvedValue(state)
    const opts = updateConsentOptions(client, '7', onChanged)
    await opts.mutationFn({ ai_processing: true })
    expect(postConsent).toHaveBeenCalledWith({ ai_processing: true })
    await opts.onSuccess(state)
    expect(client.getQueryData(consentKeys.state('7'))).toBe(state)
    expect(onChanged).toHaveBeenCalledOnce()
  })
})

describe('makeQueryClient consent refusal', () => {
  it('dispatches CONSENT_REFUSED_EVENT on a consent_required query error', async () => {
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { dispatchEvent })
    const client = makeQueryClient()
    await client.fetchQuery({
      queryKey: ['x'],
      queryFn: () => Promise.reject(new Error('{"detail":"consent_required"}')),
      retry: false,
    }).catch(() => {})
    expect(dispatchEvent).toHaveBeenCalledOnce()
    expect(dispatchEvent.mock.calls[0][0].type).toBe(CONSENT_REFUSED_EVENT)
  })
  it('stays quiet for other errors', async () => {
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { dispatchEvent })
    await makeQueryClient().fetchQuery({ queryKey: ['y'], queryFn: () => Promise.reject(new Error('boom')), retry: false }).catch(() => {})
    expect(dispatchEvent).not.toHaveBeenCalled()
  })
})
