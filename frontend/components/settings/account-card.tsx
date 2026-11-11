'use client'

import { useState, type FormEvent } from 'react'
import { UserRound } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PasswordRequirements } from '@/components/auth/password-requirements'
import { useAuth } from '@/components/auth-context'
import { passwordChecks } from '@/lib/password-checks'
import { errorCode, fieldError, isThrottled } from '@/lib/account-links'
import { useChangeEmail, useChangePassword, useResendVerification } from '@/lib/queries/account'

export function AccountCard() {
  const t = useTranslations('account.settings')
  const { user, refreshUser } = useAuth()
  const changeEmail = useChangeEmail()
  const changePassword = useChangePassword()
  const resend = useResendVerification()
  const [newEmail, setNewEmail] = useState('')
  const [emailPassword, setEmailPassword] = useState('')
  const [emailError, setEmailError] = useState<string | null>(null)
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [passwordError, setPasswordError] = useState<string | null>(null)
  const [resendError, setResendError] = useState<string | null>(null)
  if (!user) return null

  // Never show a raw body: known codes and throttling get their own text, everything else is generic.
  const describe = (err: unknown) => {
    const code = errorCode(err)
    if (code === 'wrong_password') return t('wrongPassword')
    if (code === 'email_in_use') return t('emailInUse')
    if (code === 'same_email') return t('sameEmail')
    return isThrottled(err) ? t('tryLater') : t('error')
  }

  const submitEmail = (e: FormEvent) => {
    e.preventDefault()
    setEmailError(null)
    changeEmail.mutate(
      { current_password: emailPassword, new_email: newEmail },
      {
        onSuccess: () => {
          setNewEmail('')
          setEmailPassword('')
          toast.success(t('emailSent'))
          void refreshUser({ silent: true })
        },
        onError: (err) => setEmailError(describe(err)),
      },
    )
  }

  const submitPassword = (e: FormEvent) => {
    e.preventDefault()
    setPasswordError(null)
    if (!passwordChecks(newPassword, confirmPassword).match) return
    changePassword.mutate(
      { current_password: currentPassword, new_password: newPassword },
      {
        onSuccess: () => {
          setCurrentPassword('')
          setNewPassword('')
          setConfirmPassword('')
          toast.success(t('passwordChanged'))
          void refreshUser({ silent: true })
        },
        onError: (err) => setPasswordError(fieldError(err, 'new_password') ?? describe(err)),
      },
    )
  }

  const sendAgain = () => {
    setResendError(null)
    resend.mutate(undefined, {
      onSuccess: () => {
        toast.success(t('resent'))
        void refreshUser({ silent: true })
      },
      onError: (err) => setResendError(describe(err)),
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <UserRound className="h-5 w-5" />
          {t('title')}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-6 text-start">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">{t('email')}</span>
            <span className="font-medium">{user.email || t('none')}</span>
            {user.email && <Badge variant={user.email_verified ? 'default' : 'outline'}>{user.email_verified ? t('verified') : t('unverified')}</Badge>}
          </div>
          {user.pending_email && <p className="text-sm text-muted-foreground">{t('pending', { email: user.pending_email })}</p>}
          {(user.pending_email || (user.email && !user.email_verified)) && (
            <Button type="button" size="sm" variant="outline" onClick={sendAgain} disabled={resend.isPending}>{t('resend')}</Button>
          )}
          {resendError && <p role="alert" className="text-sm text-destructive">{resendError}</p>}
        </div>

        <form onSubmit={submitEmail} className="space-y-3">
          <h3 className="text-sm font-semibold">{t('changeEmail')}</h3>
          <div className="space-y-1">
            <Label htmlFor="new-email">{t('newEmail')}</Label>
            <Input id="new-email" type="email" required autoComplete="email" value={newEmail} onChange={(e) => setNewEmail(e.target.value)} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="email-current-password">{t('currentPassword')}</Label>
            <Input id="email-current-password" type="password" required autoComplete="current-password" value={emailPassword} onChange={(e) => setEmailPassword(e.target.value)} />
          </div>
          {emailError && <p role="alert" className="text-sm text-destructive">{emailError}</p>}
          <Button type="submit" disabled={changeEmail.isPending}>{t('sendLink')}</Button>
        </form>

        <form onSubmit={submitPassword} className="space-y-3">
          <h3 className="text-sm font-semibold">{t('changePassword')}</h3>
          <div className="space-y-1">
            <Label htmlFor="current-password">{t('currentPassword')}</Label>
            <Input id="current-password" type="password" required autoComplete="current-password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="new-password">{t('newPassword')}</Label>
            <Input id="new-password" type="password" required autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="confirm-new-password">{t('confirmPassword')}</Label>
            <Input id="confirm-new-password" type="password" required autoComplete="new-password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} />
          </div>
          <PasswordRequirements password={newPassword} confirm={confirmPassword} />
          {passwordError && <p role="alert" className="text-sm text-destructive">{passwordError}</p>}
          <Button type="submit" disabled={changePassword.isPending || !passwordChecks(newPassword, confirmPassword).match}>{t('savePassword')}</Button>
        </form>
      </CardContent>
    </Card>
  )
}
