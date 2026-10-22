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

  it('invalidates the case list and calls onChanged after an update', async () => {
    const client = new QueryClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const onChanged = vi.fn()
    await updateCaseOptions(client, '5', onChanged).onSuccess!()
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['clinical', 'cases', '5'] })
    expect(onChanged).toHaveBeenCalledOnce()
  })
})
