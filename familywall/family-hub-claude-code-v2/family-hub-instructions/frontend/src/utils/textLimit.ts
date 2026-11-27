/**
 * Weighted text length (Enhancement SPEC v0.5 §3), mirrored by backend app/schemas/text.py:
 * ASCII code point = 1 unit, any other Unicode code point = 2 units. Spaces and line breaks count.
 * Text is NFC-normalised first because the server normalises before counting.
 * Emoji sequences (ZWJ, skin tones, flags) count every code point, so they may cost 4+ units.
 */
export const NOTE_TITLE_MAX = 40
export const NOTE_CONTENT_MAX = 200

export function weightedLength(text: string): number {
  let n = 0
  for (const ch of text.normalize('NFC')) n += ch.codePointAt(0)! < 0x80 ? 1 : 2
  return n
}

export function exceeds(text: string, max: number): boolean {
  return weightedLength(text) > max
}
