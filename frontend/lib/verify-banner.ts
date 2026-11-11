import type { AuthUser } from '@/lib/auth'

export function bannerState(user: Pick<AuthUser, 'email' | 'email_verified'> | null): 'none' | 'add' | 'verify' {
  if (!user || user.email_verified) return 'none'
  return user.email ? 'verify' : 'add'
}
