import { describe, it, expect } from 'vitest'
import { parsePaygPrice, paygPriceFieldValue, pricingQueryKey } from '@/lib/admin/paygPrice'

// U05: what the operator types becomes the decimal string the API takes —
// the API's own rule (positive, two decimals at most), never a float.
describe('parsePaygPrice', () => {
  it.each([
    ['12,50', '12.50'],
    ['12.50', '12.50'],
    ['12,5', '12.50'],
    ['12', '12.00'],
    [' 15,00 ', '15.00'],
    ['15,00 €', '15.00'],
    ['0,01', '0.01'],
    ['007', '7.00'],
    ['99999999,99', '99999999.99'],
  ])('accepts %s as %s', (typed, value) => {
    expect(parsePaygPrice(typed)).toEqual({ ok: true, value })
  })

  it.each([
    ['', 'Indique o preço de uma hora.'],
    ['   ', 'Indique o preço de uma hora.'],
    ['doze', 'Indique um valor em euros, por exemplo 12,50.'],
    ['-5', 'Indique um valor em euros, por exemplo 12,50.'],
    ['1.234,50', 'Indique um valor em euros, por exemplo 12,50.'],
    ['12,', 'Indique um valor em euros, por exemplo 12,50.'],
    ['12,345', 'No máximo duas casas decimais (cêntimos).'],
    ['0', 'O preço tem de ser superior a zero.'],
    ['0,00', 'O preço tem de ser superior a zero.'],
    ['100000000', 'O valor é demasiado alto.'],
  ])('refuses %j: %s', (typed, error) => {
    expect(parsePaygPrice(typed)).toEqual({ ok: false, error })
  })
})

describe('paygPriceFieldValue', () => {
  it('shows the price in force the Portuguese way, with cents', () => {
    expect(paygPriceFieldValue(11)).toBe('11,00')
    expect(paygPriceFieldValue(12.5)).toBe('12,50')
  })

  it('round-trips through the parser', () => {
    expect(parsePaygPrice(paygPriceFieldValue(12.5))).toEqual({ ok: true, value: '12.50' })
  })
})

describe('pricingQueryKey', () => {
  it('is scoped to the organisation, like every admin key', () => {
    expect(pricingQueryKey('org-1')).toEqual(['admin', 'pricing', 'org-1'])
  })
})
