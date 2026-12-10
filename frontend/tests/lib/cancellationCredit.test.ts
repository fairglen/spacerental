import { describe, it, expect } from 'vitest'
import { creditHoursFor, purchaseLabel, purchaseSourceLabels, PURCHASE_SOURCE_LABELS } from '@/lib/cancellationCredit'
import type { Booking } from '@/types'

// U05: the cancel dialog states the credit the backend will create — the
// hours paid for at the price the booking was made at, not at today's.
describe('creditHoursFor', () => {
  const paid: Booking = {
    id: 'b-1', org_id: 'org', room_id: 'r-1', user_id: 'u-1', start_time: '2030-03-04T10:00:00Z', end_time: '2030-03-04T12:00:00Z',
    duration_hours: 2, total_amount: 22, hourly_rate: 11, status: 'confirmed', payment_method: 'hourly', created_at: '', access_code: null,
    // The room shows today's price: it went up after the booking was made.
    room: { id: 'r-1', space_id: 's', org_id: 'org', name: 'Sala A', description: '', capacity: 4, hourly_rate: 15, images: [], amenities: [], color: '#A8D5BA', is_active: true },
  }

  it('divides by the booking\'s own price, so two paid hours stay two after a price change', () => {
    expect(creditHoursFor(paid)).toBe(2)
  })

  it('uses the room\'s price for a booking that carries none: a list row at the current price, or one older than U05', () => {
    expect(creditHoursFor({ ...paid, hourly_rate: null, total_amount: 30 })).toBe(2)
    const { hourly_rate: _omitted, ...older } = paid
    expect(creditHoursFor({ ...older, total_amount: 30 })).toBe(2)
  })

  it('credits nothing for a pack booking, an unpaid hold or a zero amount', () => {
    expect(creditHoursFor({ ...paid, payment_method: 'package' })).toBeNull()
    expect(creditHoursFor({ ...paid, status: 'pending', hold_expires_at: '2030-03-04T09:00:00Z' })).toBeNull()
    expect(creditHoursFor({ ...paid, total_amount: 0 })).toBeNull()
  })
})

// B65: the bank-card label in both languages; the operator's constant stays Portuguese.
describe('purchaseLabel', () => {
  const credit = { source: 'cancellation_credit' as const, purchased_at: '2026-10-01T10:00:00Z', package: null }
  const pack = {
    source: 'purchase' as const,
    purchased_at: '2026-10-01T10:00:00Z',
    package: { id: 'pkg', org_id: 'org', name: 'Pack 10h', hours: 10, price: 100, validity_days: 365, is_active: true },
  }

  it('names a credit by its cancellation date, Portuguese by default', () => {
    expect(purchaseLabel(credit)).toBe('Crédito — cancelamento de 1 out')
    expect(purchaseLabel(credit, 'pt')).toBe('Crédito — cancelamento de 1 out')
    expect(purchaseLabel(credit, 'en')).toBe('Credit — cancellation of 1 Oct')
  })

  it('names a pack by its name, with a fallback in either language', () => {
    expect(purchaseLabel(pack, 'en')).toBe('Pack 10h')
    expect(purchaseLabel({ ...pack, package: null })).toBe('Pack')
    expect(purchaseLabel({ ...pack, package: null }, 'en')).toBe('Pack')
  })
})

describe('purchase source labels', () => {
  it('keeps the operator constant Portuguese and offers the English map', () => {
    expect(PURCHASE_SOURCE_LABELS).toEqual({ purchase: 'Compra', complimentary: 'Oferta', cancellation_credit: 'Crédito de cancelamento' })
    expect(purchaseSourceLabels('pt')).toEqual(PURCHASE_SOURCE_LABELS)
    expect(purchaseSourceLabels('en')).toEqual({ purchase: 'Purchase', complimentary: 'Complimentary', cancellation_credit: 'Cancellation credit' })
  })
})
