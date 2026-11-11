'use client'

import { Suspense, useState } from 'react'
import { Link, useRouter } from '@/i18n/navigation'
import { useSearchParams } from 'next/navigation'
import { useTranslations } from 'next-intl'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PasswordRequirements } from '@/components/auth/password-requirements'
import { passwordChecks } from '@/lib/password-checks'
import { confirmPasswordReset } from '@/lib/account-api'
import { errorCode, fieldError, readResetParams } from '@/lib/account-links'

function ResetForm() {
  const t = useTranslations('account')
  const router = useRouter()
  const params = readResetParams(useSearchParams())
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [linkBad, setLinkBad] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!params || !passwordChecks(password, confirm).match) return
    setBusy(true)
    setError(null)
    try {
      await confirmPasswordReset({ ...params, new_password: password })
      router.push('/login')
    } catch (err) {
      if (errorCode(err) === 'invalid_link') setLinkBad(true)
      else setError(fieldError(err, 'new_password') ?? t('reset.error'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-dvh items-center justify-center bg-background px-4 py-8">
      <div className="w-full max-w-md rounded-2xl border border-border/60 bg-card/95 p-6 shadow-xl shadow-black/[0.03] sm:p-8">
        <h1 className="text-2xl font-bold tracking-tight text-foreground">{t('reset.title')}</h1>
        {!params || linkBad ? (
          <div className="mt-4 space-y-4">
            <div className="rounded-lg border border-destructive/25 bg-destructive/10 px-3 py-2.5 text-sm font-medium text-destructive" role="alert">
              {t('reset.invalidLink')}
            </div>
            <Link href="/forgot-password" className="text-sm font-semibold text-primary hover:text-primary/80 transition-colors">
              {t('reset.requestNew')}
            </Link>
          </div>
        ) : (
          <>
            <p className="mt-1 text-sm text-muted-foreground">{t('reset.desc')}</p>
            <form onSubmit={submit} className="mt-6 space-y-5">
              <div className="space-y-2">
                <Label htmlFor="new-password" className="text-sm font-medium">{t('reset.newPassword')}</Label>
                <Input
                  id="new-password"
                  type="password"
                  autoComplete="new-password"
                  className="h-11 bg-background/80"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="confirm-password" className="text-sm font-medium">{t('reset.confirmPassword')}</Label>
                <Input
                  id="confirm-password"
                  type="password"
                  autoComplete="new-password"
                  className="h-11 bg-background/80"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  required
                />
              </div>
              <PasswordRequirements password={password} confirm={confirm} />
              {error && (
                <div className="rounded-lg border border-destructive/25 bg-destructive/10 px-3 py-2.5 text-sm font-medium text-destructive" role="alert">
                  {error}
                </div>
              )}
              <Button type="submit" className="h-12 w-full text-base font-semibold" size="lg" disabled={busy || !passwordChecks(password, confirm).match}>
                {busy ? t('reset.saving') : t('reset.submit')}
              </Button>
            </form>
          </>
        )}
        <p className="mt-6 text-center text-sm">
          <Link href="/login" className="font-semibold text-primary hover:text-primary/80 transition-colors">
            {t('backToLogin')}
          </Link>
        </p>
      </div>
    </div>
  )
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={null}>
      <ResetForm />
    </Suspense>
  )
}
