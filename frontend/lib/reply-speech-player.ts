import { splitForSpeech } from './speech-chunks'

type FetchChunk = (text: string) => Promise<Blob>

/** Speaks a reply chunk by chunk, fetching one chunk ahead; framework-free so it can be unit-tested. */
export class ReplySpeechPlayer {
  private readonly cache = new Map<string, Blob[]>()
  private controller: AbortController | null = null
  private isSpeaking = false

  constructor(
    private readonly opts: {
      fetchChunk: FetchChunk
      playBlob: (blob: Blob, signal: AbortSignal) => Promise<void>
      onSpeakingChange: (speaking: boolean) => void
    },
  ) {}

  get speaking(): boolean {
    return this.isSpeaking
  }

  async play(messageId: string, text: string, fetchChunk: FetchChunk = this.opts.fetchChunk): Promise<void> {
    this.stop()
    const chunks = splitForSpeech(text)
    if (chunks.length === 0) return
    const controller = new AbortController()
    this.controller = controller
    const { signal } = controller
    const cached = this.cache.get(messageId) ?? []
    this.cache.set(messageId, cached)
    // Chunks fetched after a stop still land in the cache for the next replay.
    const get = (i: number) =>
      cached[i] ? Promise.resolve(cached[i]) : fetchChunk(chunks[i]).then((b) => (cached[i] = b))
    try {
      let next = get(0)
      for (let i = 0; i < chunks.length; i++) {
        const blob = await next
        if (signal.aborted) return
        if (i + 1 < chunks.length) {
          next = get(i + 1)
          next.catch(() => {}) // awaited next round; this only stops an unhandled rejection if we stop first
        }
        this.setSpeaking(true)
        await this.opts.playBlob(blob, signal)
        if (signal.aborted) return
      }
    } catch {
      if (!signal.aborted) console.warn('[Sanadi] speech chunk failed')
    } finally {
      if (this.controller === controller) {
        this.controller = null
        this.setSpeaking(false)
      }
    }
  }

  stop(): void {
    this.controller?.abort()
    this.controller = null
    this.setSpeaking(false)
  }

  private setSpeaking(speaking: boolean): void {
    if (this.isSpeaking === speaking) return
    this.isSpeaking = speaking
    this.opts.onSpeakingChange(speaking)
  }
}
