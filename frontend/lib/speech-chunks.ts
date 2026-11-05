/**
 * Split a reply into chunks of at most `maxChars` for speech. The first chunk is the first sentence alone,
 * so playback starts fast; later sentences are merged in order, so a reply needs few provider requests.
 */
export function splitForSpeech(text: string, maxChars = 400): string[] {
  const out: string[] = []
  for (const sentence of text.match(/(?:[^.!?؟…\n]|(?<=\d)\.(?=\d))+[.!?؟…]*/g) ?? []) {
    let rest = sentence.trim()
    while (rest.length > maxChars) {
      const head = rest.slice(0, maxChars + 1)
      let cut = Math.max(...['،', ',', ';'].map((c) => rest.lastIndexOf(c, maxChars - 1)))
      if (cut <= 0) cut = head.lastIndexOf(' ')
      cut = cut > 0 ? cut + 1 : maxChars
      out.push(rest.slice(0, cut).trim())
      rest = rest.slice(cut).trim()
    }
    if (!rest) continue
    const last = out.length - 1
    if (last > 0 && out[last].length + 1 + rest.length <= maxChars) out[last] += ' ' + rest
    else out.push(rest)
  }
  return out.filter(Boolean)
}
