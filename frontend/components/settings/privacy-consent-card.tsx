'use client'

import { useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import { useLocale, useTranslations } from 'next-intl'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useAuth } from '@/components/auth-context'
import { useConsent, useUpdateConsent } from '@/lib/queries/consent'

export function PrivacyConsentCard() {
  const t = useTranslations('settings')
  const tc = useTranslations('consent')
  const locale = useLocale()
  const { user, refreshUser } = useAuth()
  const [confirming, setConfirming] = useState(false)
  const [failed, setFailed] = useState(false)
  const userId = user?.id ?? ''
  const consent = useConsent(userId)
  const update = useUpdateConsent(userId, () => refreshUser({ silent: true }))
  if (!user) return null

  const patient = user.role === 'patient'
  const send = (grants: Record<string, boolean>) => {
    setFailed(false)
    update.mutate(grants, { onError: () => setFailed(true), onSettled: () => setConfirming(false) })
  }
  const toggles = [
    { kind: 'camera', label: tc('cameraLabel') },
    { kind: 'voice', label: tc('voiceLabel') },
  ] as const

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldCheck className="h-5 w-5" />
          {t('privacyTitle')}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-6 text-start">
        {patient &&
          toggles.map(({ kind, label }) => (
            <div key={kind} className="flex items-center justify-between gap-3">
              <Label htmlFor={`consent-${kind}`}>{label}</Label>
              <Switch
                id={`consent-${kind}`}
                checked={!!user.consent?.[kind]}
                disabled={update.isPending}
                onCheckedChange={(v) => send({ [kind]: v })}
              />
            </div>
          ))}

        {confirming ? (
          <div className="flex flex-col gap-3 rounded-lg border border-destructive/40 p-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-sm">{t('withdrawConfirm')}</p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => setConfirming(false)} disabled={update.isPending}>
                {t('cancel')}
              </Button>
              <Button
                variant="destructive"
                size="sm"
                disabled={update.isPending}
                onClick={() => send(patient ? { ai_processing: false } : { professional_terms: false })}
              >
                {t('confirm')}
              </Button>
            </div>
          </div>
        ) : (
          <Button variant="outline" onClick={() => setConfirming(true)}>
            {t(patient ? 'withdrawAi' : 'withdrawTerms')}
          </Button>
        )}
        {failed && <p role="alert" className="text-sm text-destructive">{t('consentError')}</p>}

        {!!consent.data?.history.length && (
          <div>
            <h3 className="mb-2 text-sm font-medium">{t('consentHistory')}</h3>
            <ul className="space-y-1 text-sm text-muted-foreground">
              {consent.data.history.map((h, i) => (
                <li key={i}>
                  {t(`kind${h.kind}` as Parameters<typeof t>[0])} · {t(h.granted ? 'granted' : 'withdrawn')} · v{h.version} ·{' '}
                  {new Date(h.at).toLocaleDateString(locale)}
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
