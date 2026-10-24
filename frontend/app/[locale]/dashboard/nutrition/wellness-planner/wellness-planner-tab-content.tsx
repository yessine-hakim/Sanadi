'use client'

import { useEffect, useRef, useState } from 'react'
import { Settings2, Sparkles } from 'lucide-react'
import { toast } from 'sonner'

import { useAuth } from '@/components/auth-context'
import { Button } from '@/components/ui/button'
import { AiDisclaimer } from '@/components/ai-disclaimer'
import { DayColumn } from '@/components/nutrition/wellness-day-column'
import { DayDetail, GeneratingState, WeekSummaryBar, WellnessSkeleton } from '@/components/nutrition/wellness-day-detail'
import { GenerateSheet } from '@/components/nutrition/wellness-generate-sheet'
import type { GenerateWellnessPlanOptions, ItemStatus } from '@/lib/wellness-api'
import { errorDetail } from '@/lib/error-detail'
import { POLL_TIMEOUT_MS, useTimedOut } from '@/lib/queries/polling'
import {
  describePlanOutcome,
  isPlanPending,
  useCurrentWellnessPlan,
  useGeneratePlan,
  useRegenerateDay,
  useSetItemStatus,
  useWellnessPlan,
  type PlanJob,
} from '@/lib/queries/wellness'

export function WellnessPlannerTabContent({
  patientId, isPatient,
}: {
  patientId?: string
  isPatient: boolean
}) {
  const { user } = useAuth()
  const pid = patientId || user?.id
  const pidKey = pid ? String(pid) : undefined
  const [selectedDay, setSelectedDay] = useState(0)
  const [showSheet, setShowSheet] = useState(false)
  const [storedJob, setJob] = useState<({ token: number; planId: number; pidKey: string | undefined } & PlanJob) | null>(null)
  // A job belongs to the patient it started under; after switching patients it is ignored.
  const job = storedJob && storedJob.pidKey === pidKey ? storedJob : null
  const tokens = useRef(0)
  const regenInFlight = useRef(false)
  const announced = useRef(0)

  const current = useCurrentWellnessPlan(pidKey)
  const plan = current.data ?? null
  // A plan reloaded mid-regeneration carries regenerating_day, so polling resumes without a local job.
  const resumeId = plan && plan.regenerating_day !== null ? plan.id : null
  const polled = useWellnessPlan(job?.planId ?? resumeId, pidKey)
  const polledPlan = polled.data
  const polling = !!polledPlan && isPlanPending(polledPlan)
  const generateMutation = useGeneratePlan()
  const regenerateMutation = useRegenerateDay()
  // The token restarts the timeout per job: after a timeout the last job's plan still reads pending.
  const timedOut = useTimedOut(polling, POLL_TIMEOUT_MS, job?.token)

  const setItemStatus = useSetItemStatus(pidKey)

  const generating =
    generateMutation.isPending || (job?.kind === 'generate' && polling && !timedOut)
  // A failed detail fetch (e.g. a caregiver cannot read the plan by id) must not leave the spinner stuck on the current plan's flag.
  // errorUpdateCount only grows; isError flips back to false on every retry of a query that has no data.
  const regenDay: number | null = regenerateMutation.isPending
    ? (regenerateMutation.variables?.dayIndex ?? null)
    : timedOut
      ? null
      : polledPlan
        ? polledPlan.regenerating_day
        : polled.errorUpdateCount > 0
          ? null
          : (plan?.regenerating_day ?? null)

  // Announce each job's outcome once: the token changes per job, so a reused plan id cannot repeat a toast.
  useEffect(() => {
    if (!job || announced.current === job.token) return
    if (timedOut) {
      announced.current = job.token
      toast.error('Still processing — check back later')
      return
    }
    if (!polledPlan || isPlanPending(polledPlan)) return
    announced.current = job.token
    const outcome = describePlanOutcome(job, polledPlan)
    if (outcome.ok) toast.success(outcome.message)
    else toast.error(outcome.message)
    if (job.kind === 'generate' && polledPlan.status === 'ready') setSelectedDay(0)
  }, [job, polledPlan, timedOut])

  const handleGenerate = async (opts: GenerateWellnessPlanOptions) => {
    setShowSheet(false)
    try {
      // A plan already pending for this patient comes back as-is, so polling it is the same flow.
      const pending = await generateMutation.mutateAsync(opts)
      setJob({ kind: 'generate', planId: pending.id, pidKey, token: ++tokens.current })
    } catch (e) {
      toast.error('Generation failed: ' + errorDetail(e))
    }
  }

  const handleRegenDay = async (dayIdx: number) => {
    if (!plan || regenDay !== null || regenInFlight.current) return
    regenInFlight.current = true
    try {
      const next = await regenerateMutation.mutateAsync({ planId: plan.id, dayIndex: dayIdx })
      setJob({ kind: 'regenerate', dayIndex: dayIdx, planId: next.id, pidKey, token: ++tokens.current })
    } catch (e) {
      toast.error('Regeneration failed: ' + errorDetail(e))
    } finally {
      regenInFlight.current = false
    }
  }

  const handleExerciseStatusChange = async (id: number, status: ItemStatus) => {
    await setItemStatus.mutateAsync({ kind: 'exercise', id, status })
  }
  const handleMealStatusChange = async (id: number, status: ItemStatus) => {
    await setItemStatus.mutateAsync({ kind: 'meal', id, status })
  }

  const selectedDayData = plan?.days.find(d => d.day_index === selectedDay) ?? plan?.days[0]

  if (current.isLoading) return <WellnessSkeleton />
  if (generating) return <GeneratingState />

  return (
    <div className="space-y-5">
      {/* Actions row */}
      <div className="flex items-center justify-between gap-3">
        <div>
          {plan ? (
            <p className="text-xs text-muted-foreground">
              Week of <span className="font-medium">{plan.week_start}</span>
              {' · '}<span className="capitalize">{plan.fitness_level}</span>
              {' · '}<span className="capitalize">{plan.goal.replace(/_/g, ' ')}</span>
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">No plan generated yet.</p>
          )}
          {plan && <AiDisclaimer className="mt-1" />}
        </div>
        <div className="flex gap-2">
          {plan && (
            <Button variant="outline" size="sm" onClick={() => setShowSheet(true)} disabled={regenDay !== null}>
              <Settings2 className="h-4 w-4 mr-1.5" />Regenerate
            </Button>
          )}
          {(!plan || !generating) && (
            <Button size="sm" onClick={() => setShowSheet(true)} disabled={!isPatient || regenDay !== null}>
              <Sparkles className="h-4 w-4 mr-1.5" />
              {plan ? 'New plan' : 'Generate plan'}
            </Button>
          )}
        </div>
      </div>

      {!isPatient && !plan && (
        <div className="rounded-lg border border-border bg-muted/30 p-4 text-sm text-muted-foreground text-center">
          Wellness plan generation is available for patient accounts only.
        </div>
      )}

      {plan && (
        <>
          <WeekSummaryBar plan={plan} />

          {/* Week summary text */}
          {(plan.week_summary.fitness_philosophy || plan.week_summary.dietary_philosophy) && (
            <p className="text-xs text-muted-foreground italic leading-relaxed">
              {plan.week_summary.fitness_philosophy}{' '}
              {plan.week_summary.dietary_philosophy}
            </p>
          )}

          {/* Horizontal week scroll */}
          <div className="overflow-x-auto pb-2 -mx-1 px-1">
            <div className="flex gap-3 min-w-max">
              {plan.days.map(day => (
                <DayColumn
                  key={day.day_index}
                  day={day}
                  weekStart={plan.week_start}
                  selected={selectedDay === day.day_index}
                  regenLoading={regenDay === day.day_index}
                  regenDisabled={regenDay !== null}
                  onSelect={() => setSelectedDay(day.day_index)}
                  onRegen={() => handleRegenDay(day.day_index)}
                />
              ))}
            </div>
          </div>

          {/* Selected day detail */}
          {selectedDayData && (
            <DayDetail
              day={selectedDayData}
              onExerciseStatusChange={handleExerciseStatusChange}
              onMealStatusChange={handleMealStatusChange}
            />
          )}
        </>
      )}

      <GenerateSheet
        open={showSheet}
        onOpenChange={setShowSheet}
        onGenerate={handleGenerate}
        generating={generating || regenDay !== null}
      />
    </div>
  )
}
