/** Split a reply into sentence-sized chunks, each at most `maxChars`, so speech can start early. */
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
    if (rest) out.push(rest)
  }
  return out.filter(Boolean)
}
