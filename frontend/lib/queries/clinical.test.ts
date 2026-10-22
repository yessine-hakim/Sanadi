import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { clinicalKeys } from './keys'
import { caseActions, updateCaseOptions } from './clinical'

vi.mock('@/lib/clinical-cases-api', () => ({
  listClinicalCases: vi.fn(),
  updateClinicalCase: vi.fn(),
}))

describe('clinical case queries', () => {
  it('keys cases by doctor', () => {
    expect(clinicalKeys.cases('5')).toEqual(['clinical', 'cases', '5'])
  })

  it('allows in-review only from open', () => {
    expect(caseActions('open')).toEqual({ markInReview: true, close: true })
    expect(caseActions('in_review')).toEqual({ markInReview: false, close: true })
  })

  it('calls onChanged only after a successful update', () => {
    const onChanged = vi.fn()
    const options = updateCaseOptions(new QueryClient(), '5', onChanged)
    options.onSuccess()
    expect(onChanged).toHaveBeenCalledOnce()
  })

  it('invalidates the case list when an update settles, even on error', async () => {
    // A 409 means a colleague closed the case first; the stale row must go.
    const client = new QueryClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const onChanged = vi.fn()
    await updateCaseOptions(client, '5', onChanged).onSettled()
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['clinical', 'cases', '5'] })
    expect(onChanged).not.toHaveBeenCalled()
  })
})
