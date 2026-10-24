'use client'

import React, { useEffect } from 'react'
import { useRouter } from '@/i18n/navigation'
import { missingConsent } from '@/lib/consent'
import { Spinner } from '@/components/ui/spinner'
import { useAuth } from '@/components/auth-context'

type AuthGuardProps = {
  children: React.ReactNode
}

export default function AuthGuard({ children }: AuthGuardProps) {
  const { user, loading } = useAuth()
  const router = useRouter()
  const gated = !loading && missingConsent(user)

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
