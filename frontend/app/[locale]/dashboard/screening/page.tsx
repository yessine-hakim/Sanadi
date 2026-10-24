'use client'

import { ChangeEvent, FormEvent, useEffect, useMemo, useState } from 'react'
import { Upload, AlertCircle, Eye } from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { fetchWithAuthRefresh, getApiUrls } from '@/lib/auth'
import { sessionUserDisplayName } from '@/lib/display-names'
import { getScreeningHistory, type ScreeningScan } from '@/lib/monitoring-api'
import RoleGuard from '@/components/auth/role-guard'
import { AiDisclaimer } from '@/components/ai-disclaimer'
import { consentRefusalMessage } from '@/lib/consent'

type TongueResult = {
  probability: number
  prediction_label: string
  heatmapBase64?: string
}

type CataractResult = {
  prediction_label: string
  prediction_index: number
  confidence: number
  p_cataract: number
  probabilities: Record<string, number>
  heatmapBase64?: string
}

function cataractLabelToPatientText(label: string): string {
  const key = label.trim().toLowerCase()
  const map: Record<string, string> = {
    normale: 'No cataract detected',
    legere: 'Mild cataract',
    moderee: 'Moderate cataract',
    severe: 'Severe cataract',
  }
  return map[key] ?? label
}

function numFromMeta(v: unknown, fallback: number): number {
  if (typeof v === 'number' && !Number.isNaN(v)) return v
  if (typeof v === 'string') {
    const n = parseFloat(v)
    if (!Number.isNaN(n)) return n
  }
  return fallback
}

function mapTongueFromScan(scan: ScreeningScan): TongueResult {
  const md = scan.metadata || {}
  return {
    probability: scan.score,
    prediction_label: scan.risk_label,
    heatmapBase64: typeof md.heatmap_base64 === 'string' ? md.heatmap_base64 : undefined,
  }
}

function mapCataractFromScan(scan: ScreeningScan): CataractResult {
  const md = scan.metadata || {}
  const raw = md.probabilities
  const probabilities: Record<string, number> = {}
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
      if (typeof v === 'number' && !Number.isNaN(v)) probabilities[k] = v
      else if (typeof v === 'string') {
        const n = parseFloat(v)
        if (!Number.isNaN(n)) probabilities[k] = n
      }
    }
  }
  return {
    prediction_label: scan.risk_label,
    prediction_index: Math.round(numFromMeta(md.prediction_index, numFromMeta(md.cataract_grade, 0))),
    confidence: numFromMeta(md.cataract_confidence, 0),
    p_cataract: numFromMeta(md.p_cataract, scan.score),
    probabilities,
    heatmapBase64: typeof md.heatmap_base64 === 'string' ? md.heatmap_base64 : undefined,
  }
}

import { useAuth } from '@/components/auth-context'
import { useTranslations } from 'next-intl'
import { Link } from '@/i18n/navigation'

export default function ScreeningPage() {
  const t = useTranslations('screening')
  const tc = useTranslations('common')
  const { user: sessionUser, loading: sessionLoading } = useAuth()
  // Only a string detail is shown; FastAPI's nested refusal detail becomes the localized consent message.
  const failureText = (data: { detail?: unknown }, fallback: string) => {
    const refusal = consentRefusalMessage(data, sessionUser?.role)
    return refusal ? tc(refusal) : typeof data?.detail === 'string' ? data.detail : fallback
  }

  const [file, setFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [tongueResult, setTongueResult] = useState<TongueResult | null>(null)
  const [isResultModalOpen, setIsResultModalOpen] = useState(false)

  // ─── Cataract (Eye Image) state ───
  const [eyeFile, setEyeFile] = useState<File | null>(null)
  const [eyePreviewUrl, setEyePreviewUrl] = useState('')
  const [eyeLoading, setEyeLoading] = useState(false)
  const [eyeError, setEyeError] = useState('')
  const [cataractResult, setCataractResult] = useState<CataractResult | null>(null)
  const [isCataractModalOpen, setIsCataractModalOpen] = useState(false)

  function onEyeFileChange(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0] ?? null
    setEyeFile(selected)
    setEyeError('')
    setCataractResult(null)
    setEyePreviewUrl(selected ? URL.createObjectURL(selected) : '')
  }

  async function onCataractSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setEyeError('')
    setCataractResult(null)

    if (!eyeFile) {
      setEyeError('Please select an eye image before uploading.')
      return
    }
    if (!sessionUser || sessionUser.role !== 'patient' || sessionUser.userId == null) {
      setEyeError('Cataract screening requires a logged-in patient account.')
      return
    }

    setEyeLoading(true)
    try {
      const { fastapi } = getApiUrls()

      const inferPayload = new FormData()
      inferPayload.append('image', eyeFile)
      const inferResponse = await fetch(`${fastapi}/screening/cataract/infer`, {
        method: 'POST',
        credentials: 'include',
        body: inferPayload,
      })
      if (!inferResponse.ok) {
        const data = await inferResponse.json().catch(() => ({}))
        throw new Error(failureText(data, 'Cataract inference failed.'))
      }
      const inferData = await inferResponse.json()

      const result: CataractResult = {
        prediction_label: inferData.prediction_label,
        prediction_index: inferData.prediction_index,
        confidence: inferData.confidence,
        p_cataract: inferData.p_cataract,
        probabilities: inferData.probabilities,
      }

      // Try to also fetch the Grad-CAM (best-effort)
      const gradcamPayload = new FormData()
      gradcamPayload.append('image', eyeFile)
      const gradcamResponse = await fetch(`${fastapi}/screening/cataract/gradcam`, {
        method: 'POST',
        credentials: 'include',
        body: gradcamPayload,
      })
      if (gradcamResponse.ok) {
        const gradcamData = await gradcamResponse.json()
        result.heatmapBase64 = gradcamData.heatmap_base64
      }

      setCataractResult(result)
      setIsCataractModalOpen(true)
    } catch (submitError) {
      setEyeError(submitError instanceof Error ? submitError.message : 'Request failed.')
    } finally {
      setEyeLoading(false)
    }
  }

  const riskPercent = useMemo(() => {
    const probs = [tongueResult?.probability, cataractResult?.p_cataract].filter(
      (v): v is number => typeof v === 'number',
    )
    if (!probs.length) return 0
    return Math.round((probs.reduce((sum, v) => sum + v, 0) / probs.length) * 100)
  }, [tongueResult, cataractResult])

  // Restore latest screening scores from Django (survives logout / new session).
  useEffect(() => {
    if (sessionLoading) return
    if (!sessionUser || sessionUser.role !== 'patient' || sessionUser.userId == null) return

    let cancelled = false
    void (async () => {
      try {
        const { modalities } = await getScreeningHistory()
        if (cancelled) return
        for (const block of modalities) {
          const scan = block.latest
          if (!scan) continue
          if (block.modality === 'tongue') setTongueResult(mapTongueFromScan(scan))
          if (block.modality === 'cataract') setCataractResult(mapCataractFromScan(scan))
        }
      } catch {
        // DB or API unavailable — keep empty UI
      }
    })()

    return () => {
      cancelled = true
    }
  }, [sessionLoading, sessionUser])

  function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0] ?? null
    setFile(selected)
    setError('')
    setTongueResult(null)
    setPreviewUrl(selected ? URL.createObjectURL(selected) : '')
  }

  async function onTongueSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setTongueResult(null)

    if (!file) {
      setError('Please select an image before submitting.')
      return
    }

    if (!sessionUser) {
      setError('You must login first.')
      return
    }
    
    if (sessionUser.role !== 'patient' || sessionUser.userId == null) {
      setError('Screening is only available to patient accounts with a valid session.')
      return
    }

    setLoading(true)
    try {
      const { fastapi } = getApiUrls()
      const payload = new FormData()
      payload.append('image', file)

      const response = await fetchWithAuthRefresh(`${fastapi}/screening/tongue/infer`, {
        method: 'POST',
        credentials: 'include',
        body: payload,
      })

      if (!response.ok) {
        const data = await response.json().catch(() => ({}))
        throw new Error(failureText(data, 'Tongue screening request failed.'))
      }
      const data = await response.json()
      const result = {
        probability: data.probability,
        prediction_label: data.prediction_label,
        heatmapBase64: undefined,
      }

      const gradcamPayload = new FormData()
      gradcamPayload.append('image', file)
      const gradcamResponse = await fetchWithAuthRefresh(`${fastapi}/screening/tongue/gradcam`, {
        method: 'POST',
        credentials: 'include',
        body: gradcamPayload,
      })
      if (gradcamResponse.ok) {
        const gradcamData = await gradcamResponse.json()
        result.heatmapBase64 = gradcamData.heatmap_base64
      }

      setTongueResult(result)
      setIsResultModalOpen(true)
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : 'Request failed.')
    } finally {
      setLoading(false)
    }
  }

  if (sessionLoading) {
    return (
      <div className="space-y-6 p-4 sm:p-6">
        <p className="text-sm text-muted-foreground">{t('loadingSession')}</p>
      </div>
    )
  }

  const viewerName = sessionUserDisplayName(sessionUser)

  return (
    <RoleGuard
      allowedRoles={['patient']}
      title={t('unavailableTitle')}
      description={t('unavailableDesc')}
    >
      <div className="space-y-6 p-4 sm:p-6">
        <Dialog open={isResultModalOpen} onOpenChange={setIsResultModalOpen}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t('tongueDialogTitle')}</DialogTitle>
              <DialogDescription>
                {viewerName
                  ? t('tongueDialogDescWithName', { name: viewerName })
                  : t('tongueDialogDesc')}
              </DialogDescription>
            </DialogHeader>

            {tongueResult ? (
              <div className="space-y-3">
                <div className="flex items-center justify-between rounded-lg border p-3">
                  <span className="text-sm text-muted-foreground">{t('predictionLabel')}</span>
                  <Badge>{tongueResult.prediction_label}</Badge>
                </div>
                <div className="flex items-center justify-between rounded-lg border p-3">
                  <span className="text-sm text-muted-foreground">{t('probabilityLabel')}</span>
                  <span className="font-semibold">{Math.round(tongueResult.probability * 100)}%</span>
                </div>
                {tongueResult.heatmapBase64 ? (
                  <div className="rounded-lg border p-2">
                    <p className="text-sm text-muted-foreground mb-2">{t('gradCamTitle')}</p>
                    <img
                      src={`data:image/jpeg;base64,${tongueResult.heatmapBase64}`}
                      alt="Tongue Grad-CAM"
                      className="w-full h-48 object-cover rounded"
                    />
                  </div>
                ) : null}
              </div>
            ) : null}
            <AiDisclaimer />

            <DialogFooter>
              <Button onClick={() => setIsResultModalOpen(false)}>{t('closeBtn')}</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

        {/* Cataract Result Dialog */}
        <Dialog open={isCataractModalOpen} onOpenChange={setIsCataractModalOpen}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t('cataractDialogTitle')}</DialogTitle>
              <DialogDescription>
                {viewerName
                  ? t('cataractDialogDescWithName', { name: viewerName })
                  : t('cataractDialogDesc')}
              </DialogDescription>
            </DialogHeader>

            {cataractResult ? (
              <div className="space-y-3">
                <div className="flex items-center justify-between rounded-lg border p-3">
                  <span className="text-sm text-muted-foreground">{t('severityLabel')}</span>
                  <Badge>{cataractLabelToPatientText(cataractResult.prediction_label)}</Badge>
                </div>
                <div className="flex items-center justify-between rounded-lg border p-3">
                  <span className="text-sm text-muted-foreground">{t('confidenceLabel')}</span>
                  <span className="font-semibold">
                    {Math.round(cataractResult.confidence * 100)}%
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-lg border p-3">
                  <span className="text-sm text-muted-foreground">{t('likelihoodOfCataract')}</span>
                  <span className="font-semibold">
                    {Math.round(cataractResult.p_cataract * 100)}%
                  </span>
                </div>
                <div className="rounded-lg border p-3">
                  <p className="text-sm text-muted-foreground mb-2">{t('breakdownTitle')}</p>
                  <ul className="space-y-1 text-xs">
                    {Object.entries(cataractResult.probabilities)
                      .sort(([, a], [, b]) => b - a)
                      .map(([label, prob]) => (
                      <li key={label} className="flex justify-between">
                        <span>{cataractLabelToPatientText(label)}</span>
                        <span className="font-mono">{(prob * 100).toFixed(1)}%</span>
                      </li>
                    ))}
                  </ul>
                </div>
                {cataractResult.heatmapBase64 ? (
                  <div className="rounded-lg border p-2">
                    <p className="text-sm text-muted-foreground mb-2">{t('gradCamTitle')}</p>
                    <img
                      src={`data:image/jpeg;base64,${cataractResult.heatmapBase64}`}
                      alt="Cataract Grad-CAM"
                      className="w-full h-48 object-cover rounded"
                    />
                  </div>
                ) : null}
              </div>
            ) : null}
            <AiDisclaimer />

            <DialogFooter>
              <Button onClick={() => setIsCataractModalOpen(false)}>{t('closeBtn')}</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

        <div>
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">{t('title')}</h1>
          <p className="text-muted-foreground mt-2">{t('subtitle')}</p>
        </div>

        {/* Upload Sections */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* Tongue Image */}
          <Card className="flex flex-col">
            <CardHeader>
              <CardTitle className="text-lg flex items-center gap-2">
                <Upload className="h-5 w-5 text-health-warning" />
                {t('tongueImage')}
              </CardTitle>
              <CardDescription>{t('tongueDesc')}</CardDescription>
            </CardHeader>
            <CardContent className="flex-1 flex flex-col justify-center gap-4">
              <form className="space-y-3" onSubmit={onTongueSubmit}>
                <Input type="file" accept="image/*" onChange={onFileChange} required />

                {previewUrl ? (
                  <div className="rounded-lg border p-2">
                    <img src={previewUrl} alt="Tongue preview" className="h-36 w-full object-cover rounded" />
                  </div>
                ) : null}

                <Button type="submit" className="w-full" disabled={loading}>
                  {loading ? t('analyzingLabel') : t('runTongueScreening')}
                </Button>
              </form>
            </CardContent>
          </Card>

          {/* Cataract Image — MobileNet inference */}
          <Card className="flex flex-col">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-lg">
                <Eye className="h-5 w-5 text-health-success" />
                {t('cataractImage')}
              </CardTitle>
              <CardDescription>{t('cataractDesc')}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-1 flex-col justify-center gap-4">
              <form className="space-y-3" onSubmit={onCataractSubmit}>
                <Input
                  type="file"
                  accept="image/*"
                  onChange={onEyeFileChange}
                  required
                />
                {eyePreviewUrl ? (
                  <div className="rounded-lg border p-2">
                    <img
                      src={eyePreviewUrl}
                      alt="Eye preview"
                      className="h-36 w-full rounded object-cover"
                    />
                  </div>
                ) : null}

                {eyeError ? (
                  <p className="flex items-start gap-2 text-sm text-destructive">
                    <AlertCircle className="h-4 w-4 mt-0.5" />
                    {eyeError}
                  </p>
                ) : null}

                <Button type="submit" className="w-full" disabled={eyeLoading}>
                  {eyeLoading ? t('analyzingLabel') : t('runCataractScreening')}
                </Button>
              </form>

              <Button variant="outline" className="w-full" asChild>
                <Link href="/dashboard/screening/cataract">{t('advancedDetection')}</Link>
              </Button>
            </CardContent>
          </Card>
        </div>

        {/* AI Predictions */}
        <Card>
          <CardHeader>
            <CardTitle>{t('aiAssessmentTitle')}</CardTitle>
            <CardDescription>{t('aiAssessmentDesc')}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="space-y-4">
              <div className="p-4 border border-border rounded-lg">
                <div className="mb-2 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <span className="font-medium">{t('overallRiskScore')}</span>
                  <Badge className="text-lg px-3 py-1">{riskPercent}</Badge>
                </div>
                <div className="w-full bg-muted rounded-full h-2">
                  <div
                    className="bg-linear-to-r from-health-success via-health-warning to-health-danger h-2 rounded-full"
                    style={{ width: `${riskPercent}%` }}
                  />
                </div>
                <div className="text-xs text-muted-foreground mt-2 space-y-1">
                  {tongueResult ? (
                    <p>
                      {t('tongueLabel')} <span className="font-medium text-foreground">{tongueResult.prediction_label}</span>
                    </p>
                  ) : null}
                  {cataractResult ? (
                    <p>
                      {t('cataractLabel')} <span className="font-medium text-foreground">{cataractResult.prediction_label}</span>{' '}
                      ({t('pCataractLabel')} {Math.round(cataractResult.p_cataract * 100)}%)
                    </p>
                  ) : null}
                  {!tongueResult && !cataractResult ? (
                    <p>{t('submitToPopulate')}</p>
                  ) : null}
                </div>
              </div>

              {error ? <p className="text-sm text-destructive">{error}</p> : null}

              {tongueResult ? (
                <div className="rounded-lg border p-3">
                  <p className="text-sm text-muted-foreground">{t('latestTongueResult')}</p>
                  <p className="font-semibold mt-1">
                    {tongueResult.prediction_label} ({Math.round(tongueResult.probability * 100)}%)
                  </p>
                  <Button variant="link" className="px-0 h-auto mt-1" onClick={() => setIsResultModalOpen(true)}>
                    {t('viewFullDetails')}
                  </Button>
                </div>
              ) : null}

              {cataractResult ? (
                <div className="rounded-lg border p-3">
                  <p className="text-sm text-muted-foreground">{t('latestCataractResult')}</p>
                  <p className="font-semibold mt-1">
                    {cataractResult.prediction_label} ({t('confidenceWith')} {Math.round(cataractResult.confidence * 100)}%)
                  </p>
                  <p className="text-xs text-muted-foreground mt-1">
                    {t('pCataractLabel')} {Math.round(cataractResult.p_cataract * 100)}% · {t('severityIndex')} {cataractResult.prediction_index}
                  </p>
                  <Button variant="link" className="px-0 h-auto mt-1" onClick={() => setIsCataractModalOpen(true)}>
                    {t('viewFullDetails')}
                  </Button>
                </div>
              ) : null}

              {tongueResult || cataractResult ? <AiDisclaimer /> : null}

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div className="p-3 bg-muted rounded-lg">
                  <p className="text-sm text-muted-foreground">{t('tongueExamination')}</p>
                  <p className="font-semibold text-health-warning">
                    {tongueResult ? `${Math.round(tongueResult.probability * 100)}% ${tongueResult.prediction_label}` : t('notAnalyzedYet')}
                  </p>
                  <p className="text-xs text-muted-foreground mt-1">
                    {tongueResult ? t('tongueExamDesc') : t('uploadTongueAndRun')}
                  </p>
                </div>
                <div className="p-3 bg-muted rounded-lg">
                  <p className="text-sm text-muted-foreground">{t('eyeCataract')}</p>
                  <p
                    className={`font-semibold ${
                      cataractResult ? 'text-health-success' : 'text-muted-foreground'
                    }`}
                  >
                    {cataractResult
                      ? `${Math.round(cataractResult.p_cataract * 100)}% · ${cataractResult.prediction_label}`
                      : t('notAnalyzedYet')}
                  </p>
                  <p className="text-xs text-muted-foreground mt-1">
                    {cataractResult ? t('mobilenetDesc') : t('uploadEyeAndRun')}
                  </p>
                  {cataractResult ? (
                    <Button variant="link" className="px-0 h-auto mt-1" onClick={() => setIsCataractModalOpen(true)}>
                      {t('openResult')}
                    </Button>
                  ) : null}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Explainability */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <AlertCircle className="h-5 w-5" />
              {t('explainabilityTitle')}
            </CardTitle>
            <CardDescription>{t('explainabilityDesc')}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-2">
                <p className="font-medium text-sm">{t('tongueImageLabel')}</p>
                {tongueResult?.heatmapBase64 ? (
                  <div className="bg-muted rounded-lg p-2 aspect-square">
                    <img
                      src={`data:image/jpeg;base64,${tongueResult.heatmapBase64}`}
                      alt="Tongue Grad-CAM heatmap"
                      className="h-full w-full rounded object-cover"
                    />
                  </div>
                ) : (
                  <div className="bg-muted rounded-lg p-3 aspect-square flex items-center justify-center">
                    <p className="text-xs text-center text-muted-foreground">
                      {t('runTongueForHeatmap')}
                    </p>
                  </div>
                )}
              </div>
              <div className="space-y-2">
                <p className="font-medium text-sm">{t('eyeLabel')}</p>
                {cataractResult?.heatmapBase64 ? (
                  <div className="bg-muted rounded-lg p-2 aspect-square">
                    <img
                      src={`data:image/jpeg;base64,${cataractResult.heatmapBase64}`}
                      alt="Cataract Grad-CAM heatmap"
                      className="h-full w-full rounded object-cover"
                    />
                  </div>
                ) : (
                  <div className="bg-muted rounded-lg p-3 aspect-square flex items-center justify-center">
                    <p className="text-xs text-center text-muted-foreground">
                      {t('runCataractForHeatmap')}
                    </p>
                  </div>
                )}
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </RoleGuard>
  )
}
