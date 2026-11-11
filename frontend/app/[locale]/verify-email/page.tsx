'use client'

import { Suspense, useEffect, useRef, useState } from 'react'
import { Link } from '@/i18n/navigation'
import { useSearchParams } from 'next/navigation'
import { useTranslations } from 'next-intl'
import { verifyEmail } from '@/lib/account-api'
import { useAuth } from '@/components/auth-context'
import { errorCode } from '@/lib/account-links'

type State = 'verifying' | 'verified' | 'invalidLink' | 'emailInUse' | 'error'

function Verify() {
  const t = useTranslations('account')
  const token = useSearchParams().get('token')
  const [state, setState] = useState<State>(token ? 'verifying' : 'invalidLink')
  const sent = useRef(false)
  const { user, refreshUser } = useAuth()
  const signedIn = !!user

  useEffect(() => {
    if (!token || sent.current) return
    sent.current = true // React runs effects twice in dev; send the token once
    verifyEmail(token)
      .then(() => {
        setState('verified')
        if (signedIn) void refreshUser({ silent: true }) // drop the verify banner without a reload
      })
      .catch((err) => {
        const code = errorCode(err)
        setState(code === 'invalid_link' ? 'invalidLink' : code === 'email_in_use' ? 'emailInUse' : 'error')
      })
  }, [token]) // eslint-disable-line react-hooks/exhaustive-deps -- once per token; the auth state may load after

  const bad = state !== 'verifying' && state !== 'verified'
  return (
    <div className="flex min-h-dvh items-center justify-center bg-background px-4 py-8">
      <div className="w-full max-w-md rounded-2xl border border-border/60 bg-card/95 p-6 text-center shadow-xl shadow-black/[0.03] sm:p-8">
        <p
          role={bad ? 'alert' : 'status'}
          className={bad ? 'text-sm font-medium text-destructive' : 'text-sm text-foreground'}
        >
          {t(`verify.${state}`)}
        </p>
        {state !== 'verifying' && (
          <p className="mt-6 text-sm">
            <Link href="/login" className="font-semibold text-primary hover:text-primary/80 transition-colors">
              {state === 'verified' ? t('verify.continue') : t('backToLogin')}
            </Link>
          </p>
        )}
      </div>
    </div>
  )
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={null}>
      <Verify />
    </Suspense>
  )
}
