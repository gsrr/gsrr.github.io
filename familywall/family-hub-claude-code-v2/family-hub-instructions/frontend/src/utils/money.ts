/**
 * Money handling without floating point: decimal strings <-> BigInt cents.
 * The server is the source of truth; these helpers only parse input and render previews.
 */

const MONEY_RE = /^\d{1,16}(\.\d{1,2})?$/

export function isValidAmount(s: string): boolean {
  return MONEY_RE.test(s.trim()) && parseCents(s) > 0n
}

/** "12.3" -> 1230n, "-5.00" -> -500n. Throws on invalid input. */
export function parseCents(s: string): bigint {
  const t = s.trim()
  const m = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(t)
  if (!m) throw new Error(`invalid money: ${s}`)
  const [, neg, int, frac = ''] = m
  const cents = BigInt(int) * 100n + BigInt(frac.padEnd(2, '0') || '0')
  return neg ? -cents : cents
}

export function centsToString(c: bigint): string {
  const neg = c < 0n
  const abs = neg ? -c : c
  const int = abs / 100n
  const frac = (abs % 100n).toString().padStart(2, '0')
  return `${neg ? '-' : ''}${int.toString()}.${frac}`
}

/** "1234567.5" -> "1,234,567.50" (with optional sign). */
export function formatMoney(s: string, opts: { sign?: boolean } = {}): string {
  const c = parseCents(s)
  const neg = c < 0n
  const [int, frac] = centsToString(neg ? -c : c).split('.')
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const sign = neg ? '−' : opts.sign && c > 0n ? '+' : ''
  return `${sign}${grouped}.${frac}`
}

export function addMoney(a: string, b: string): string {
  return centsToString(parseCents(a) + parseCents(b))
}
