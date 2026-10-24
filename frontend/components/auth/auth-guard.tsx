'use client'

import React, { useEffect, useRef } from 'react'
import { usePathname, useRouter } from '@/i18n/navigation'
import { missingConsent } from '@/lib/consent'
import { Spinner } from '@/components/ui/spinner'
import { useAuth } from '@/components/auth-context'

type AuthGuardProps = {
  children: React.ReactNode
}

export default function AuthGuard({ children }: AuthGuardProps) {
  const { user, loading, refreshUser } = useAuth()
  const router = useRouter()
  const pathname = usePathname()
  const gated = !loading && missingConsent(user)

  // Re-read consent on each navigation, so a withdrawal elsewhere or a version bump applies; the provider loads the first.
  const lastPath = useRef(pathname)
  useEffect(() => {
    if (lastPath.current === pathname) return
    lastPath.current = pathname
    void refreshUser({ silent: true })
  }, [pathname, refreshUser])

  // The locale-aware router adds the locale prefix.
  useEffect(() => {
    if (gated) router.replace('/consent')
  }, [gated, router])

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Spinner />
      </div>
    )
  }

  if (!user || gated) {
    // Redirection is handled by AuthProvider's useEffect, 
    // but we return null here to avoid rendering children.
    return null
  }

  return <>{children}</>
}
