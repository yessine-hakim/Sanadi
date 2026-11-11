import { useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { changeEmail, changePassword, resendVerification } from '@/lib/account-api'

// Not invalidated on success: the current user lives in AuthContext (refreshUser), not in a query key.
// `client` stays in the signature to match the other options factories; the card calls refreshUser itself.
export const changePasswordOptions = (client: QueryClient) => {
  void client
  return { mutationFn: (body: Parameters<typeof changePassword>[0]) => changePassword(body) }
}

export const changeEmailOptions = (client: QueryClient) => {
  void client
  return { mutationFn: (body: Parameters<typeof changeEmail>[0]) => changeEmail(body) }
}

export const resendVerificationOptions = (client: QueryClient) => {
  void client
  return { mutationFn: () => resendVerification() }
}

export const useChangePassword = () => useMutation(changePasswordOptions(useQueryClient()))
export const useChangeEmail = () => useMutation(changeEmailOptions(useQueryClient()))
export const useResendVerification = () => useMutation(resendVerificationOptions(useQueryClient()))
