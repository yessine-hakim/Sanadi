export type PollOptions = { intervalMs?: number; timeoutMs?: number; signal?: AbortSignal }

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    const onAbort = () => {
      clearTimeout(timer)
      reject(signal!.reason)
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

/** Calls `fetcher` every `intervalMs` until `isDone`; a failed fetch is retried until the timeout. */
export async function pollUntil<T>(
  fetcher: () => Promise<T>,
  isDone: (value: T) => boolean,
  { intervalMs = 2000, timeoutMs = 600_000, signal }: PollOptions = {},
): Promise<T> {
  const deadline = Date.now() + timeoutMs
  for (;;) {
    signal?.throwIfAborted()
    let fetched: { value: T } | undefined
    try {
      fetched = { value: await fetcher() }
    } catch {
      // By design every fetch error (even a permanent 404/401) is retried until the timeout.
    }
    signal?.throwIfAborted()
    if (fetched && isDone(fetched.value)) return fetched.value // a throwing predicate rejects
    if (Date.now() >= deadline) throw new Error('Timed out waiting for the job to finish')
    await wait(intervalMs, signal)
  }
}
