/** The API clients throw the raw response body as the message; show the backend's `detail` when it is JSON. */
export function errorDetail(e: unknown): string {
  const text = e instanceof Error ? e.message : 'unknown error'
  try {
    const detail = (JSON.parse(text) as { detail?: unknown }).detail
    return typeof detail === 'string' ? detail : text
  } catch {
    return text
  }
}
