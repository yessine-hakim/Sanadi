/** The uid and token of a reset link, or null when either is missing. */
export function readResetParams(search: URLSearchParams): { uid: string; token: string } | null {
  const uid = search.get('uid')
  const token = search.get('token')
  return uid && token ? { uid, token } : null
}

/** The `code` in a rejected API call's JSON body (the client throws the raw body text), or null. */
export function errorCode(err: unknown): string | null {
  if (!(err instanceof Error)) return null
  try {
    const code = (JSON.parse(err.message) as { code?: unknown } | null)?.code
    return typeof code === 'string' ? code : null
  } catch {
    return null
  }
}

/** First message of a DRF field error such as {"new_password": ["too short"]}, or null. */
export function fieldError(err: unknown, field: string): string | null {
  if (!(err instanceof Error)) return null
  try {
    const v = (JSON.parse(err.message) as Record<string, unknown> | null)?.[field]
    return Array.isArray(v) && typeof v[0] === 'string' ? v[0] : null
  } catch {
    return null
  }
}

/** DRF 429 body ("Request was throttled..."); the client keeps only the raw body, not the status. */
export function isThrottled(err: unknown): boolean {
  return err instanceof Error && /throttled/i.test(err.message)
}
