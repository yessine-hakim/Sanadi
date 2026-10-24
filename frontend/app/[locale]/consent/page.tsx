'use client'

import { useState } from 'react'
import { useTranslations } from 'next-intl'
import { useRouter } from '@/i18n/navigation'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { Spinner } from '@/components/ui/spinner'
import { useAuth } from '@/components/auth-context'
import { useUpdateConsent } from '@/lib/queries/consent'

// Not wrapped in AuthGuard: the guard sends users without consent here.
export default function ConsentPage() {
  const t = useTranslations('consent')
  const { user, loading, refreshUser, logout } = useAuth()
  const router = useRouter()
  // null until toggled: start from the saved opt-ins, so a revisit or version bump does not withdraw them.
  const [cameraChoice, setCamera] = useState<boolean | null>(null)
  const [voiceChoice, setVoice] = useState<boolean | null>(null)
  const [error, setError] = useState<string | null>(null)
  const update = useUpdateConsent(user?.id ?? '', refreshUser)

  // AuthProvider sends an unauthenticated visitor to /login.
  if (loading || !user) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Spinner />
      </div>
    )
  }

  const patient = user.role === 'patient'
  const camera = cameraChoice ?? !!user.consent?.camera
  const voice = voiceChoice ?? !!user.consent?.voice
  const submit = () => {
    setError(null)
    update.mutate(patient ? { ai_processing: true, camera, voice } : { professional_terms: true }, {
      onSuccess: () => router.replace(user.role === 'doctor' ? '/dashboard' : '/dashboard/monitoring'),
      onError: () => setError(t('error')),
    })
  }
  const points = patient ? ['patientPoint1', 'patientPoint2', 'patientPoint3'] : ['proPoint1', 'proPoint2', 'proPoint3']

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <Card className="w-full max-w-xl">
        <CardHeader>
          <CardTitle>{t(patient ? 'patientTitle' : 'proTitle')}</CardTitle>
          {patient && <CardDescription>{t('patientIntro')}</CardDescription>}
        </CardHeader>
        <CardContent className="flex flex-col gap-4 text-start">
          <ul className="list-disc ps-5 space-y-2 text-sm">
            {points.map((k) => (
              <li key={k}>{t(k)}</li>
            ))}
          </ul>
          {patient && (
            <>
              <div className="flex items-center gap-2">
                <Checkbox id="camera" checked={camera} onCheckedChange={(v) => setCamera(v === true)} />
                <Label htmlFor="camera">{t('cameraLabel')}</Label>
              </div>
              <div className="flex items-center gap-2">
                <Checkbox id="voice" checked={voice} onCheckedChange={(v) => setVoice(v === true)} />
                <Label htmlFor="voice">{t('voiceLabel')}</Label>
              </div>
            </>
          )}
          {error && <p role="alert" className="text-sm text-destructive break-words">{error}</p>}
          <Button onClick={submit} disabled={update.isPending}>
            {t(patient ? 'agree' : 'acknowledge')}
          </Button>
          <Button variant="ghost" onClick={() => void logout()}>
            {t('signOut')}
          </Button>
          {user.consent && <p className="text-xs text-muted-foreground">{t('version', { version: user.consent.version })}</p>}
        </CardContent>
      </Card>
    </div>
  )
}
