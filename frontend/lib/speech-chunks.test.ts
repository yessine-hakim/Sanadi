import { describe, expect, it } from 'vitest'
import { splitForSpeech } from './speech-chunks'

const words = (s: string) => s.split(/\s+/).filter(Boolean)

describe('splitForSpeech', () => {
  it('splits after sentence ends including Arabic', () => {
    expect(splitForSpeech('عسلامة. كيفك؟ لاباس!')).toEqual(['عسلامة.', 'كيفك؟ لاباس!'])
  })

  it('keeps the first sentence alone and merges the rest', () => {
    expect(splitForSpeech('One. Two. Three. Four. Five.')).toHaveLength(2)
  })

  it('merged chunks stay within the limit', () => {
    const sentence = 'This sentence is about fifty characters long, ok. '
    const input = 'Hello. ' + sentence.repeat(20)
    const chunks = splitForSpeech(input)
    expect(chunks[0]).toBe('Hello.')
    expect(chunks.length).toBeGreaterThan(2)
    expect(words(chunks.join(' '))).toEqual(words(input))
    for (const c of chunks) expect(c.length).toBeLessThanOrEqual(400)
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

  it('never exceeds the limit when punctuation falls at the limit', () => {
    const inputs = ['a'.repeat(400) + ',' + 'b'.repeat(50), 'كلمة،'.repeat(200)]
    for (const input of inputs) {
      const chunks = splitForSpeech(input)
      expect(chunks.join('')).toBe(input)
      for (const c of chunks) expect(c.length).toBeLessThanOrEqual(400)
    }
  })

  it('hard-cuts a long run with no spaces or punctuation', () => {
    const input = 'x'.repeat(900)
    const chunks = splitForSpeech(input)
    expect(chunks.join('')).toBe(input)
    for (const c of chunks) expect(c.length).toBeLessThanOrEqual(400)
  })

  it('does not split decimal numbers', () => {
    expect(splitForSpeech('Your glucose was 7.2 mmol/L. Take 3.5 units.')).toEqual([
      'Your glucose was 7.2 mmol/L.',
      'Take 3.5 units.',
    ])
  })
})
