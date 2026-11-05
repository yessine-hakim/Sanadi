import { afterEach, describe, expect, it, vi } from 'vitest'
import { ReplySpeechPlayer } from './reply-speech-player'

type Deferred<T> = { promise: Promise<T>; resolve: (v: T) => void; reject: (e: unknown) => void }

function deferred<T>(): Deferred<T> {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

const TEXT = 'One. Two. Three.' // speaks as 'One.' then 'Two. Three.'
const flush = () => new Promise((r) => setTimeout(r, 0))

/** Fetches resolve at once unless a test takes them over; every playBlob waits for the test. */
function setup(failOn?: string) {
  const fetched: string[] = []
  const names = new Map<Blob, string>()
  const plays: { name: string; signal: AbortSignal; done: Deferred<void> }[] = []
  const speaking: boolean[] = []
  const fetchChunk = vi.fn(async (text: string) => {
    fetched.push(text)
    if (text === failOn) throw new Error('429')
    const blob = new Blob([text])
    names.set(blob, text)
    return blob
  })
  const player = new ReplySpeechPlayer({
    fetchChunk,
    playBlob: (blob, signal) => {
      const done = deferred<void>()
      plays.push({ name: names.get(blob)!, signal, done })
      return done.promise
    },
    onSpeakingChange: (s) => speaking.push(s),
  })
  /** Finish whatever chunk is playing now. */
  const finishCurrent = async () => {
    await flush()
    plays.at(-1)!.done.resolve()
    await flush()
  }
  return { player, fetchChunk, fetched, plays, speaking, finishCurrent }
}

afterEach(() => vi.restoreAllMocks())

describe('ReplySpeechPlayer', () => {
  it('plays chunks in order', async () => {
    const { player, plays, speaking, finishCurrent } = setup()
    const done = player.play('m1', TEXT)
    for (let i = 0; i < 2; i++) await finishCurrent()
    await done
    expect(plays.map((p) => p.name)).toEqual(['One.', 'Two. Three.'])
    expect(speaking).toEqual([true, false])
    expect(player.speaking).toBe(false)
  })

  it('requests chunk 2 before chunk 1 finishes', async () => {
    const { player, fetchChunk, plays } = setup()
    void player.play('m1', TEXT)
    await flush()
    expect(plays).toHaveLength(1)
    expect(fetchChunk).toHaveBeenCalledTimes(2)
    player.stop()
  })

  it('a failing chunk stops quietly', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const { player, plays, speaking, finishCurrent } = setup('Two. Three.')
    const done = player.play('m1', TEXT)
    await finishCurrent()
    await expect(done).resolves.toBeUndefined()
    expect(plays.map((p) => p.name)).toEqual(['One.'])
    expect(speaking).toEqual([true, false])
    expect(warn).toHaveBeenCalledWith('[Sanadi] speech chunk failed')
  })

  it('stop() aborts the current chunk', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const { player, plays, speaking } = setup()
    const done = player.play('m1', TEXT)
    await flush()
    player.stop()
    expect(plays[0].signal.aborted).toBe(true)
    expect(player.speaking).toBe(false)
    plays[0].done.reject(new DOMException('aborted', 'AbortError'))
    await done
    expect(plays).toHaveLength(1)
    expect(speaking).toEqual([true, false])
    expect(warn).not.toHaveBeenCalled()
  })

  it('play() while playing stops the previous message', async () => {
    const { player, plays, speaking } = setup()
    void player.play('m1', TEXT)
    await flush()
    const first = plays[0].signal
    void player.play('m2', 'Hello.')
    expect(first.aborted).toBe(true)
    plays[0].done.resolve()
    await flush()
    expect(plays.map((p) => p.name)).toEqual(['One.', 'Hello.'])
    expect(speaking).toEqual([true, false, true])
    player.stop()
  })

  it('replay uses the cache', async () => {
    const { player, fetchChunk, finishCurrent } = setup()
    const first = player.play('m1', TEXT)
    for (let i = 0; i < 2; i++) await finishCurrent()
    await first
    fetchChunk.mockClear()
    const again = player.play('m1', TEXT)
    for (let i = 0; i < 2; i++) await finishCurrent()
    await again
    expect(fetchChunk).not.toHaveBeenCalled()
  })

  it('stop during a fetch plays nothing and keeps the fetched chunk', async () => {
    const { player, plays, speaking, fetchChunk, finishCurrent } = setup()
    const pending = deferred<Blob>()
    const blob = new Blob(['One.'])
    fetchChunk.mockImplementationOnce(() => pending.promise)
    const done = player.play('m1', TEXT)
    player.stop()
    pending.resolve(blob)
    await done
    expect(plays).toHaveLength(0)
    expect(speaking).toEqual([])
    fetchChunk.mockClear()
    void player.play('m1', TEXT)
    await finishCurrent()
    expect(fetchChunk.mock.calls.map((c) => c[0])).toEqual(['Two. Three.'])
    player.stop()
  })

  it('a per-call fetcher overrides the default', async () => {
    const { player, fetchChunk } = setup()
    const own = vi.fn(async () => new Blob(['x']))
    void player.play('m1', TEXT, own)
    await flush()
    expect(own).toHaveBeenCalledTimes(2)
    expect(fetchChunk).not.toHaveBeenCalled()
    player.stop()
  })

  it('empty text and idle stop() never signal', async () => {
    const { player, speaking } = setup()
    await player.play('m1', '  ')
    player.stop()
    expect(speaking).toEqual([])
  })
})
