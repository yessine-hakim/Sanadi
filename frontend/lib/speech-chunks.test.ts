import { describe, expect, it } from 'vitest'
import { splitForSpeech } from './speech-chunks'

const words = (s: string) => s.split(/\s+/).filter(Boolean)

describe('splitForSpeech', () => {
  it('splits after sentence ends including Arabic', () => {
    expect(splitForSpeech('عسلامة. كيفك؟ لاباس!')).toEqual(['عسلامة.', 'كيفك؟', 'لاباس!'])
  })

  it('keeps every word in order', () => {
    const cases = [
      'مرحبا، كيف حالك اليوم، أتمنى أن تكون بخير',
      'كلمة '.repeat(180),
      'Je suis fatigué، برشا. ok',
    ]
    for (const input of cases) {
      const chunks = splitForSpeech(input)
      expect(words(chunks.join(' '))).toEqual(words(input))
      for (const c of chunks) expect(c.length).toBeLessThanOrEqual(400)
    }
  })

  it('empty text gives no chunks', () => {
    expect(splitForSpeech('')).toEqual([])
    expect(splitForSpeech('  ')).toEqual([])
  })
})
