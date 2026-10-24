'use client'

import { useEffect, useState } from 'react'
import { Download, FileUp, Loader2 } from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { AiDisclaimer } from '@/components/ai-disclaimer'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Badge } from '@/components/ui/badge'
import { errorDetail } from '@/lib/error-detail'
import { requestDocumentDownload, type ExtractedDocument, type MedicationExtractionRow } from '@/lib/documents-api'
import { isDocumentPending, useDocument, useDocuments, useUploadDocument } from '@/lib/queries/documents'
import { POLL_TIMEOUT_MS, useTimedOut } from '@/lib/queries/polling'
import { DoctorPatientPicker } from '@/components/dashboard/doctor-patient-picker'
import { useAuth } from '@/components/auth-context'

function formatExtraction(ex: ExtractedDocument | null) {
  if (!ex) return null
  const skip = new Set(['medications'])
  const rows: [string, string][] = []
  for (const [k, v] of Object.entries(ex)) {
    if (skip.has(k)) continue
    if (v === null || v === undefined || v === '') continue
    rows.push([k, typeof v === 'object' ? JSON.stringify(v) : String(v)])
  }
  return rows
}

function getVerificationBadgeClass(status?: string) {
  switch (status) {
    case 'matched':
      return 'bg-health-success/10 text-health-success border-health-success/20'
    case 'ambiguous':
      return 'bg-health-warning/10 text-health-warning border-health-warning/20'
    case 'failed':
      return 'bg-destructive/10 text-destructive border-destructive/20'
    default:
      return 'bg-muted text-muted-foreground border-border'
  }
}

export type MedicalDocumentsSectionProps = {
  /**
   * When set, non-patient viewers use this patient id (e.g. Care Circle header).
   * Omit to keep an internal picker (not used on Care Circle today).
   */
  linkedPatientId?: string
}

export function MedicalDocumentsSection({ linkedPatientId }: MedicalDocumentsSectionProps) {
  const { user } = useAuth()
  const [internalPatientId, setInternalPatientId] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const [downloadBusy, setDownloadBusy] = useState(false)

  const isPatient = user?.role === 'patient'
  const useLinkedScope = typeof linkedPatientId === 'string' && !isPatient

  const patientId = (isPatient ? (user?.id ?? '') : useLinkedScope ? linkedPatientId : internalPatientId).trim()

  useEffect(() => {
    if (user && isPatient) {
      setInternalPatientId('')
    }
  }, [user, isPatient])

  const list = useDocuments(patientId)
  const items = list.data?.items ?? []
  // A selection that is not in the current patient's list falls back to the first row, so a patient switch cannot show stale data.
  const effectiveId = selectedId && items.some((d) => d.id === selectedId) ? selectedId : (items[0]?.id ?? null)
  const detail = useDocument(effectiveId)
  const selected = detail.data ?? items.find((d) => d.id === effectiveId) ?? null

  const upload = useUploadDocument(patientId)
  const { reset: resetUpload } = upload // stable: bound once per observer
  const uploading = upload.isPending
  const selectedPending = !!selected && isDocumentPending(selected)
  const timedOut = useTimedOut(selectedPending, POLL_TIMEOUT_MS, effectiveId)

  // A patient switch clears the old patient's errors and detaches the upload observer; the in-flight upload still completes.
  useEffect(() => {
    resetUpload()
    setDownloadError(null)
  }, [patientId, resetUpload])

  const failureMessage =
    selected?.processing_status === 'failed' ? selected.error_message || 'Document processing failed' : null
  const error =
    downloadError ??
    (upload.error ? errorDetail(upload.error) : null) ??
    (list.error ? errorDetail(list.error) : null) ??
    (detail.error ? errorDetail(detail.error) : null) ??
    failureMessage ??
    (timedOut ? 'Still processing — check back later' : null)

  const onDownload = async () => {
    if (!selected) return
    setDownloadBusy(true)
    setDownloadError(null)
    resetUpload()
    try {
      const result = await requestDocumentDownload(selected.id)
      if (result.kind === 'url') {
        window.open(result.url, '_blank', 'noopener,noreferrer')
      } else {
        const href = URL.createObjectURL(result.blob)
        const a = document.createElement('a')
        a.href = href
        a.download = result.filename
        a.click()
        URL.revokeObjectURL(href)
      }
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : 'Download failed')
    } finally {
      setDownloadBusy(false)
    }
  }

  const onUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const input = e.target
    const file = input.files?.[0]
    if (!file || !patientId) return
    setDownloadError(null)
    try {
      const doc = await upload.mutateAsync(file)
      setSelectedId(doc.id)
    } catch {
      // the mutation error is shown through `error` above
    } finally {
      input.value = ''
    }
  }

  const extraction = selected?.extracted_json ?? null
  const meds: MedicationExtractionRow[] = Array.isArray(extraction?.medications)
    ? extraction.medications
    : []

  const showInlinePicker = !isPatient && !useLinkedScope

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <FileUp className="h-5 w-5" />
          Medical documents
        </CardTitle>
        <CardDescription>
          Your health records are analyzed automatically.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {user && showInlinePicker && (
          <div className="flex items-end gap-2 mb-4">
            <div className="flex-1 space-y-2 max-w-md">
              <DoctorPatientPicker
                id="patient-id"
                label="Patient"
                description="Search by name — only patients you are linked to."
                value={internalPatientId}
                onChange={setInternalPatientId}
              />
            </div>
          </div>
        )}

        <div className="space-y-2">
          <Label htmlFor="file-up">Upload new document</Label>
          <Input
            id="file-up"
            type="file"
            accept="image/jpeg,image/png,image/webp,application/pdf"
            disabled={uploading || !patientId}
            onChange={(e) => void onUpload(e)}
          />
          {(uploading || (selectedPending && !timedOut)) && <p className="text-sm text-muted-foreground flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Analyzing Document...</p>}
        </div>

        {error && <p className="text-sm text-destructive">{error}</p>}

        <div className="grid gap-4 lg:grid-cols-2">
          <div>
            <h4 className="text-sm font-medium mb-2">Recent uploads</h4>
            <ul className="space-y-2 max-h-48 overflow-y-auto border border-border rounded-md p-2">
              {items.length === 0 && <li className="text-sm text-muted-foreground">No documents yet.</li>}
              {items.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    className={`text-left w-full text-sm p-2 rounded hover:bg-muted ${effectiveId === d.id ? 'bg-muted' : ''}`}
                    onClick={() => {
                      resetUpload()
                      setSelectedId(d.id)
                    }}
                  >
                    <span className="font-medium truncate block">{d.original_filename}</span>
                    <span className="text-xs text-muted-foreground flex gap-2 flex-wrap">
                      {d.document_type_detected && <Badge variant="outline">{d.document_type_detected}</Badge>}
                      <span>{new Date(d.created_at).toLocaleString()}</span>
                      {d.llm_refinement_status && <Badge variant="secondary">{d.llm_refinement_status}</Badge>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h4 className="text-sm font-medium mb-2">Extracted summary</h4>
            {!selected && <p className="text-sm text-muted-foreground">Select a document.</p>}
            {selected && (
              <div className="space-y-3 text-sm border border-border rounded-md p-3 max-h-96 overflow-y-auto">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="w-full sm:w-auto"
                  disabled={downloadBusy}
                  onClick={() => void onDownload()}
                >
                  {downloadBusy ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Download className="h-4 w-4" />
                  )}
                  <span className="ml-2">Download original</span>
                </Button>
                <dl className="space-y-1">
                  {formatExtraction(extraction)?.map(([k, v]) => (
                    <div key={k} className="grid grid-cols-[1fr_2fr] gap-2">
                      <dt className="text-muted-foreground">{k}</dt>
                      <dd className="break-words">{v}</dd>
                    </div>
                  ))}
                </dl>
                <AiDisclaimer />
                {meds.length > 0 && (
                  <div>
                    <p className="font-medium mb-1">Medications</p>
                    <ul className="list-disc pl-4 space-y-1">
                      {meds.map((m, i) => (
                        <li key={i} className="space-y-1">
                          <div>
                            {[m.name, m.dosage, m.frequency]
                              .map((x) => (typeof x === 'string' ? x : x != null ? String(x) : ''))
                              .filter(Boolean)
                              .join(' · ') || JSON.stringify(m)}
                          </div>
                          {m.instructions && (
                            <div className="text-[11px] italic text-muted-foreground leading-tight">
                              Dir: {m.instructions}
                            </div>
                          )}
                          {m.verification && (
                            <div className="flex flex-wrap items-center gap-2 text-xs">
                              <Badge variant="outline" className={getVerificationBadgeClass(m.verification.status)}>
                                {m.verification.status ?? 'unverified'}
                              </Badge>
                              {m.verification.name_display && <span>RxNorm: {m.verification.name_display}</span>}
                              {m.verification.rxcui && <span>RxCUI {m.verification.rxcui}</span>}
                              {m.verification.note && (
                                <span className="text-muted-foreground">{m.verification.note}</span>
                              )}
                            </div>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {selected.raw_ocr_text && (
                  <details className="text-xs">
                    <summary className="cursor-pointer text-muted-foreground">Raw OCR text</summary>
                    <pre className="mt-2 whitespace-pre-wrap break-words max-h-40 overflow-y-auto bg-muted/50 p-2 rounded">
                      {selected.raw_ocr_text}
                    </pre>
                  </details>
                )}
              </div>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
