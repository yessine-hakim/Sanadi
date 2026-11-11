'use client'

import { useState } from 'react'
import { useTranslations } from 'next-intl'
import { X } from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '@/components/auth-context'
import { Button } from '@/components/ui/button'
import { Link } from '@/i18n/navigation'
import { isThrottled } from '@/lib/account-links'
import { useResendVerification } from '@/lib/queries/account'
import { bannerState } from '@/lib/verify-banner'

const KEY = 'sanadi-verify-banner-dismissed'

function wasDismissed() {
  try {
    return sessionStorage.getItem(KEY) === '1'
  } catch {
    return false
  }
}

export function VerifyEmailBanner() {
  const t = useTranslations('account.banner')
  const { user, loading } = useAuth()
  const resend = useResendVerification()
  const [dismissed, setDismissed] = useState(wasDismissed)
  const state = loading ? 'none' : bannerState(user)
  if (state === 'none' || dismissed) return null

  const dismiss = () => {
    setDismissed(true)
    try {
      sessionStorage.setItem(KEY, '1')
    } catch {
      // private mode: dismissed for this view only
    }
  }
  const send = () =>
    resend.mutate(undefined, {
      onSuccess: () => toast.success(t('resent')),
      onError: (err) => toast.error(isThrottled(err) ? t('tryLater') : t('error')),
    })

  return (
    <div role="status" className="flex flex-wrap items-center gap-3 border-b bg-amber-50 px-4 py-2 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100">
      <span className="flex-1">{state === 'add' ? t('add') : t('verify')}</span>
      {state === 'add' ? (
        <Link href="/dashboard/settings" className="font-medium underline">{t('addLink')}</Link>
      ) : (
        <Button size="sm" variant="outline" onClick={send} disabled={resend.isPending}>{t('resend')}</Button>
      )}
      <button type="button" onClick={dismiss} aria-label={t('dismiss')} className="rounded p-1 hover:bg-black/5">
        <X className="h-4 w-4" />
      </button>
    </div>
  )
}
