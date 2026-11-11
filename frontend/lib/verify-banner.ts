import type { AuthUser } from '@/lib/auth'

export function bannerState(user: Pick<AuthUser, 'email' | 'email_verified' | 'pending_email'> | null): 'none' | 'add' | 'verify' {
  if (!user || user.email_verified) return 'none'
  return user.email || user.pending_email ? 'verify' : 'add'
}
