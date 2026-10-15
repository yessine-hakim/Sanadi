import { environmentManager } from '@tanstack/react-query'
import { afterEach, beforeEach, vi } from 'vitest'

/**
 * Call inside a `describe`: fake timers plus a client-side environment. TanStack disables `refetchInterval` when it
 * thinks it runs on a server (no `window`, as in vitest's node env), so polling tests need the override.
 */
export function useFakeTimersAsClient() {
  beforeEach(() => {
    environmentManager.setIsServer(() => false)
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
    environmentManager.setIsServer(() => typeof window === 'undefined')
  })
}
