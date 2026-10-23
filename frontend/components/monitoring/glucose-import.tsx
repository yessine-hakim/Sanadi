'use client'

import { useId, useState, type ChangeEvent, type FormEvent } from 'react'
import { Loader2 } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { DateOrder, GlucoseImportResult } from '@/lib/glucose-api'
import { importErrorKind, type ImportErrorKind } from '@/lib/glucose-format'
import { useImportGlucose, useUndoImport } from '@/lib/queries/glucose'

// The backend rejects larger files too; checking here saves the upload.
const MAX_BYTES = 10 * 1024 * 1024
const MAX_SHOWN_ERRORS = 10

type Problem = ImportErrorKind | 'not_csv'
const PROBLEM_KEY: Record<Problem, string> = {
  ambiguous_date_order: 'errAmbiguous',
  file_too_large: 'errTooLarge',
  unreadable_csv: 'errUnreadable',
  not_csv: 'errNotCsv',
  other: 'errOther',
}

export function GlucoseImport({ patientId }: { patientId: string }) {
  const t = useTranslations('monitoring.glucose.import')
  const id = useId()
  const importCsv = useImportGlucose(patientId)
  const undo = useUndoImport(patientId)

  const [file, setFile] = useState<File | null>(null)
  // Changing the key remounts the file input, the only way to clear it.
  const [inputKey, setInputKey] = useState(0)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [result, setResult] = useState<GlucoseImportResult | null>(null)
  const [undone, setUndone] = useState(false)
  const [undoFailed, setUndoFailed] = useState(false)

  const upload = (dateOrder?: DateOrder) => {
    if (!file) return
    setProblem(null)
    setResult(null)
    setUndone(false)
    setUndoFailed(false)
    importCsv.mutate(
      { file, dateOrder },
      {
        onSuccess: (r) => {
          setResult(r)
          setFile(null)
          setInputKey((k) => k + 1)
        },
        // The file stays selected so the date-order choice can resubmit it.
        onError: (err) => setProblem(importErrorKind(err)),
      },
    )
  }

  const onPick = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0] ?? null
    // The last result (and its Undo) stays; upload() replaces it when a new import starts.
    if (picked && !/\.csv$/i.test(picked.name)) {
      setFile(null)
      setProblem('not_csv')
      setInputKey((k) => k + 1)
    } else if (picked && picked.size > MAX_BYTES) {
      setFile(null)
      setProblem('file_too_large')
      setInputKey((k) => k + 1)
    } else {
      setFile(picked)
      setProblem(null)
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    upload()
  }

  const onUndo = () => {
    if (!result) return
    setUndoFailed(false)
    undo.mutate(result.batch, { onSuccess: () => setUndone(true), onError: () => setUndoFailed(true) })
  }

  const pending = importCsv.isPending
  // A late undo result must not land on a newer import, so nothing new starts while one is in flight.
  const busy = pending || undo.isPending
  const errorId = `${id}-error`

  return (
    <section aria-labelledby={`${id}-title`} className="mt-6 space-y-3 border-t pt-4">
      <div>
        <h3 id={`${id}-title`} className="text-sm font-semibold">
          {t('title')}
        </h3>
        <p className="text-xs text-muted-foreground">{t('hint')}</p>
      </div>

      <form onSubmit={onSubmit} aria-busy={pending} className="flex flex-col gap-3 sm:flex-row sm:items-end">
        <div className="min-w-0 flex-1 space-y-2">
          <Label htmlFor={`${id}-file`}>{t('fileLabel')}</Label>
          <Input
            key={inputKey}
            id={`${id}-file`}
            type="file"
            accept=".csv,text/csv"
            disabled={busy}
            onChange={onPick}
            aria-invalid={problem !== null && problem !== 'ambiguous_date_order'}
            aria-describedby={problem ? errorId : undefined}
          />
        </div>
        <Button type="submit" disabled={!file || busy}>
          {pending ? <Loader2 className="animate-spin" aria-hidden /> : null}
          {pending ? t('uploading') : t('submit')}
        </Button>
      </form>

      {problem ? (
        <div id={errorId} role="alert" className="space-y-2 text-sm text-destructive">
          <p>{t(PROBLEM_KEY[problem])}</p>
          {problem === 'ambiguous_date_order' && file ? (
            <div role="group" aria-label={t('orderLabel')} className="flex flex-wrap gap-2">
              <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => upload('dmy')}>
                {t('dayFirst')}
              </Button>
              <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => upload('mdy')}>
                {t('monthFirst')}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {result ? (
        <div role="status" className="space-y-2 rounded-lg border bg-card p-3 text-sm">
          {undone ? (
            <p className="font-medium text-health-success">{t('undone')}</p>
          ) : (
            <>
              <p className="font-medium text-health-success">{t('imported', { count: result.imported })}</p>
              <ul className="list-disc ps-5 text-muted-foreground">
                <li>{t('skipped', { count: result.skipped_duplicate })}</li>
                <li>{t('rejected', { count: result.rejected })}</li>
              </ul>
              {result.errors.length > 0 ? (
                <div>
                  <p className="text-xs font-medium">{t('errorsTitle')}</p>
                  <ul className="list-disc ps-5 text-xs text-muted-foreground">
                    {result.errors.slice(0, MAX_SHOWN_ERRORS).map((msg, i) => (
                      <li key={i} className="break-words">
                        {msg}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {undoFailed ? (
                <p role="alert" className="text-destructive">
                  {t('undoError')}
                </p>
              ) : null}
              <Button type="button" variant="outline" size="sm" disabled={undo.isPending} onClick={onUndo}>
                {undo.isPending ? t('undoing') : t('undo')}
              </Button>
            </>
          )}
        </div>
      ) : null}
    </section>
  )
}
