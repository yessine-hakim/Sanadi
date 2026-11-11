'use client'

import { useState } from 'react'
import { Link } from '@/i18n/navigation'
import { useTranslations } from 'next-intl'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { requestPasswordReset } from '@/lib/account-api'

export default function ForgotPasswordPage() {
  const t = useTranslations('account')
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await requestPasswordReset(email)
    } catch {
      // Same confirmation either way: the page must not reveal whether an address exists.
    } finally {
      setBusy(false)
      setSent(true)
    }
  }

  return (
    <div className="flex min-h-dvh items-center justify-center bg-background px-4 py-8">
      <div className="w-full max-w-md rounded-2xl border border-border/60 bg-card/95 p-6 shadow-xl shadow-black/[0.03] sm:p-8">
        <h1 className="text-2xl font-bold tracking-tight text-foreground">{t('forgot.title')}</h1>
        {sent ? (
          <p className="mt-4 text-sm text-muted-foreground" role="status">{t('forgot.sent')}</p>
        ) : (
          <>
            <p className="mt-1 text-sm text-muted-foreground">{t('forgot.desc')}</p>
            <form onSubmit={submit} className="mt-6 space-y-5">
              <div className="space-y-2">
                <Label htmlFor="email" className="text-sm font-medium">{t('forgot.email')}</Label>
                <Input
                  id="email"
                  type="email"
                  autoComplete="email"
                  placeholder={t('forgot.emailPlaceholder')}
                  className="h-11 bg-background/80"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </div>
              <Button type="submit" className="h-12 w-full text-base font-semibold" size="lg" disabled={busy}>
                {busy ? t('forgot.sending') : t('forgot.submit')}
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
