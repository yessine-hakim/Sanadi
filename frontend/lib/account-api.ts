import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

type S = components['schemas']

// These replies have no body, so no unwrap; a non-2xx still rejects (the client middleware throws).
export const requestPasswordReset = async (email: string): Promise<void> => {
  await djangoApi.POST('/api/auth/password-reset/', { body: { email } })
}

export const confirmPasswordReset = async (body: S['PasswordResetConfirmRequest']): Promise<void> => {
  await djangoApi.POST('/api/auth/password-reset/confirm/', { body })
}

export const verifyEmail = (token: string) => unwrap(djangoApi.POST('/api/auth/verify-email/', { body: { token } }))

export const changePassword = async (body: S['PasswordChangeRequest']): Promise<void> => {
  await djangoApi.POST('/api/v1/me/password', { body })
}

export const changeEmail = async (body: { current_password: string; new_email: string }): Promise<void> => {
  await djangoApi.POST('/api/v1/me/email', { body })
}

export const resendVerification = async (): Promise<void> => {
  await djangoApi.POST('/api/v1/me/email/resend')
}
