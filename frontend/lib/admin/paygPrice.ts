/**
 * The avulso hourly price as an operator types it (U05): "12,5", "12.50",
 * "12" → the decimal string the API takes ("12.50"). Money is never parsed
 * into a float on its way to the API, so 12,345 is refused here, not rounded.
 *
 * The same rule as the API's `PaygHourlyRate`: positive, two decimals at
 * most, under 100 000 000.
 */
export type PaygPriceInput = { ok: true; value: string } | { ok: false; error: string }

const AMOUNT = /^(\d+)(?:[.,](\d+))?$/

export function parsePaygPrice(raw: string): PaygPriceInput {
  const text = raw.trim().replace(/\s*€$/, '')
  if (text === '') return { ok: false, error: 'Indique o preço de uma hora.' }
  const match = AMOUNT.exec(text)
  if (!match) return { ok: false, error: 'Indique um valor em euros, por exemplo 12,50.' }
  const [, euros, cents = ''] = match
  if (cents.length > 2) return { ok: false, error: 'No máximo duas casas decimais (cêntimos).' }
  const whole = euros.replace(/^0+(?=\d)/, '')
  if (whole.length > 8) return { ok: false, error: 'O valor é demasiado alto.' }
  const value = `${whole}.${cents.padEnd(2, '0')}`
  if (Number(value) <= 0) return { ok: false, error: 'O preço tem de ser superior a zero.' }
  return { ok: true, value }
}

/** 11 → "11,00": what the field shows for the price in force. */
export function paygPriceFieldValue(amount: number): string {
  return amount.toFixed(2).replace('.', ',')
}

/** `['admin', 'pricing', org]`: the card and the room forms read one answer. */
export function pricingQueryKey(orgId: string | null) {
  return ['admin', 'pricing', orgId] as const
}
