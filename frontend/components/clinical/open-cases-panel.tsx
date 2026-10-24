'use client'

import { useState } from 'react'
import { useTranslations } from 'next-intl'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { AiDisclaimer } from '@/components/ai-disclaimer'
import { Textarea } from '@/components/ui/textarea'
import type { ClinicalCase } from '@/lib/clinical-cases-api'
import { caseActions, useClinicalCases, useUpdateClinicalCase } from '@/lib/queries/clinical'

export function OpenCasesPanel({ doctorId, onChanged }: { doctorId: string; onChanged: () => void }) {
  const t = useTranslations('clinical')
  const { data, isError } = useClinicalCases(doctorId)
  const update = useUpdateClinicalCase(doctorId, onChanged)
  const [closingId, setClosingId] = useState<number | null>(null)
  const [note, setNote] = useState('')

  const cancelClose = () => {
    setClosingId(null)
    setNote('')
  }
  const confirmClose = (c: ClinicalCase) =>
    update.mutate({ id: c.id, status: 'closed', note: note.trim() }, { onSuccess: cancelClose })

  const items = data?.items ?? []

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('openCasesTitle')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {isError ? (
          <p className="text-sm text-destructive">{t('openCasesError')}</p>
        ) : (
          items.length === 0 && <p className="text-sm text-muted-foreground">{t('noOpenCases')}</p>
        )}
        {items.map((c) => {
          const actions = caseActions(c.status)
          const closing = closingId === c.id
          return (
            <div key={c.id} className="space-y-2 rounded-lg border p-4">
              <div className="flex flex-wrap items-center gap-2">
                <p className="font-medium">{c.patient_name}</p>
                <Badge variant="outline">{c.kind === 'crisis' ? t('caseKindCrisis') : t('caseKindReview')}</Badge>
                <Badge variant="outline">{c.status === 'open' ? t('caseStatusOpen') : t('caseStatusInReview')}</Badge>
              </div>
              <p className="text-sm text-muted-foreground">{c.summary}</p>
              <p className="text-xs text-muted-foreground">
                {new Date(c.created_at).toLocaleString()}
                {c.physician_name === null && ` • ${t('caseUnassigned')}`}
              </p>
              {closing ? (
                <div className="space-y-2">
                  <Textarea
                    aria-label={t('caseCloseNote')}
                    placeholder={t('caseCloseNote')}
                    maxLength={2000}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                  <div className="flex gap-2">
                    <Button size="sm" disabled={!note.trim() || update.isPending} onClick={() => confirmClose(c)}>
                      {t('caseConfirmClose')}
                    </Button>
                    <Button size="sm" variant="outline" onClick={cancelClose}>
                      {t('caseCancel')}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="flex gap-2">
                  {actions.markInReview && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={update.isPending}
                      onClick={() => update.mutate({ id: c.id, status: 'in_review' })}
                    >
                      {t('caseMarkInReview')}
                    </Button>
                  )}
                  {actions.close && (
                    <Button size="sm" variant="outline" onClick={() => setClosingId(c.id)}>
                      {t('caseClose')}
                    </Button>
                  )}
                </div>
              )}
            </div>
          )
        })}
        {update.isError && <p className="text-sm text-destructive">{update.error.message}</p>}
        <AiDisclaimer className="mt-2" />
      </CardContent>
    </Card>
  )
}
