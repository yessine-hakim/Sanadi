import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { changeEmail, changePassword, resendVerification } from '@/lib/account-api'
import { changeEmailOptions, changePasswordOptions, resendVerificationOptions } from './account'

vi.mock('@/lib/account-api', () => ({
  changePassword: vi.fn(),
  changeEmail: vi.fn(),
  resendVerification: vi.fn(),
}))

describe('account mutation options', () => {
  const client = new QueryClient()
  it('changePassword calls the API', async () => {
    const body = { current_password: 'a', new_password: 'b' }
    await changePasswordOptions(client).mutationFn(body)
    expect(changePassword).toHaveBeenCalledWith(body)
  })
  it('changeEmail calls the API', async () => {
    const body = { current_password: 'a', new_email: 'x@y.z' }
    await changeEmailOptions(client).mutationFn(body)
    expect(changeEmail).toHaveBeenCalledWith(body)
  })
  it('resendVerification calls the API', async () => {
    await resendVerificationOptions(client).mutationFn()
    expect(resendVerification).toHaveBeenCalled()
  })
})
