import { describe, it, expect } from 'vitest'
import {
  cn, formatCurrency, STATUS_LABELS, STATUS_COLORS, cancellationEligibility, formatHours,
  statusLabels, formatBookingCost, fillTemplate,
} from '@/lib/utils'
import { packSplitLine, packSplitLines, formatDate, formatDateShort, dateFnsLocale } from '@/lib/dates'

describe('cn', () => {
  it('merges class names', () => {
    expect(cn('a', 'b')).toContain('a')
    expect(cn('a', 'b')).toContain('b')
  })
  it('handles conditional classes', () => {
    expect(cn('a', false && 'b', 'c')).not.toContain('b')
  })
})

describe('formatCurrency', () => {
  it('formats euros in pt-PT', () => {
    expect(formatCurrency(11)).toMatch(/11/)
    expect(formatCurrency(11)).toMatch(/€/)
  })
  it('handles decimals', () => {
    expect(formatCurrency(11.5)).toMatch(/11/)
  })
  // U06: the amount first in Portuguese (the default), the symbol first in English.
  it('follows the UI locale when given one', () => {
    expect(formatCurrency(12.5).replace(/\s/g, ' ')).toBe('12,50 €')
    expect(formatCurrency(12.5, 'pt')).toBe(formatCurrency(12.5))
    expect(formatCurrency(12.5, 'en')).toBe('€12.50')
    expect(formatCurrency(1250, 'en')).toBe('€1,250.00')
  })
})

describe('STATUS_LABELS', () => {
  it('has Portuguese labels for all statuses', () => {
    expect(STATUS_LABELS.pending).toBe('Pendente')
    expect(STATUS_LABELS.confirmed).toBe('Confirmado')
    expect(STATUS_LABELS.cancelled).toBe('Cancelado')
    expect(STATUS_LABELS.completed).toBe('Concluído')
  })
})

describe('STATUS_COLORS', () => {
  it('returns CSS classes for each status', () => {
    expect(STATUS_COLORS.confirmed).toBeTruthy()
    expect(STATUS_COLORS.cancelled).toBeTruthy()
  })
})

describe('cancellationEligibility (C07)', () => {
  const now = new Date('2026-09-17T12:00:00Z')
  const at = (iso: string, status: 'pending' | 'confirmed' | 'cancelled' | 'completed' = 'confirmed') => ({
    start_time: iso,
    status,
  })

  it('allows a booking exactly 24h ahead (backend rejects only strictly less)', () => {
    expect(cancellationEligibility(at('2026-09-18T12:00:00Z'), now).eligible).toBe(true)
  })
  it('refuses one second inside the window and says why', () => {
    const result = cancellationEligibility(at('2026-09-18T11:59:59Z'), now)
    expect(result.eligible).toBe(false)
    expect(result.reason).toMatch(/24 horas/)
  })
  it('refuses cancelled and completed bookings', () => {
    expect(cancellationEligibility(at('2026-09-25T12:00:00Z', 'cancelled'), now).eligible).toBe(false)
    expect(cancellationEligibility(at('2026-09-25T12:00:00Z', 'completed'), now).eligible).toBe(false)
  })
})

describe('formatHours (B29/B30)', () => {
  it('drops a zero fraction and keeps real ones with a Portuguese comma', () => {
    expect(formatHours(10)).toBe('10h')
    expect(formatHours(3)).toBe('3h')
    expect(formatHours(7.5)).toBe('7,5h')
    expect(formatHours(0.25)).toBe('0,25h')
  })
})

describe('cancellationEligibility for checkout holds (C03)', () => {
  const now = new Date('2026-09-17T12:00:00Z')
  it('lets an unpaid hold go at any time, even inside 24h', () => {
    expect(cancellationEligibility({ start_time: '2026-09-17T14:00:00Z', status: 'pending', hold_expires_at: '2026-09-17T12:15:00Z' }, now).eligible).toBe(true)
  })
  it('keeps the 24h rule for a pending series occurrence (no hold deadline)', () => {
    expect(cancellationEligibility({ start_time: '2026-09-17T14:00:00Z', status: 'pending', hold_expires_at: null }, now).eligible).toBe(false)
  })
  it('has nothing to cancel on expired or paid-unfulfilled rows', () => {
    expect(cancellationEligibility({ start_time: '2026-09-25T14:00:00Z', status: 'expired' }, now).eligible).toBe(false)
    expect(cancellationEligibility({ start_time: '2026-09-25T14:00:00Z', status: 'paid_unfulfilled' }, now).eligible).toBe(false)
  })
  it('labels every status in Portuguese', () => {
    expect(STATUS_LABELS.expired).toBe('Expirada')
    expect(STATUS_LABELS.paid_unfulfilled).toMatch(/Paga/)
    expect(STATUS_COLORS.expired).toBeTruthy()
    expect(STATUS_COLORS.paid_unfulfilled).toBeTruthy()
  })
})

// A01: a booking the operator settled outside the platform.
describe('formatBookingCost for manual bookings', () => {
  it('shows the pack share actually debited, and what an operator still has to settle (H03)', async () => {
    const { formatBookingCost } = await import('@/lib/utils')
    expect(formatBookingCost({ payment_method: 'package', duration_hours: 12, total_amount: 132, package_hours_used: 12 })).toBe('12h do pack')
    expect(formatBookingCost({ payment_method: 'package', duration_hours: 12, total_amount: 132, package_hours_used: 11 })).toBe('11h do pack + 1h por acertar')
    // Pre-H02 rows never carried the field: the whole duration was the share.
    expect(formatBookingCost({ payment_method: 'package', duration_hours: 3, total_amount: 33 })).toBe('3h do pack')
  })

  it('says it was paid on site rather than showing an amount', async () => {
    const { formatBookingCost } = await import('@/lib/utils')
    expect(formatBookingCost({ payment_method: 'manual', duration_hours: 2, total_amount: 22 })).toBe('Pago no local')
  })
})

// B65: the same helpers in English when a customer page passes its locale;
// the operator pages keep calling them without one and stay Portuguese.
describe('locale-aware labels (B65)', () => {
  const now = new Date('2026-09-17T12:00:00Z')

  it('statusLabels follows the locale and STATUS_LABELS is the Portuguese map', () => {
    expect(statusLabels('en')).toEqual({
      pending: 'Pending', confirmed: 'Confirmed', cancelled: 'Cancelled',
      completed: 'Completed', expired: 'Expired', paid_unfulfilled: 'Paid, no slot',
    })
    expect(statusLabels('pt')).toEqual(STATUS_LABELS)
  })

  it('cancellationEligibility gives its reason in English when asked', () => {
    expect(cancellationEligibility({ start_time: '2026-09-18T11:59:59Z', status: 'confirmed' }, now, 'en').reason)
      .toBe('Cancellation is only possible up to 24 hours before the start.')
    expect(cancellationEligibility({ start_time: '2026-09-25T12:00:00Z', status: 'cancelled' }, now, 'en').reason).toBe('Booking already cancelled.')
    expect(cancellationEligibility({ start_time: '2026-09-25T12:00:00Z', status: 'paid_unfulfilled' }, now, 'en').reason)
      .toBe('The space will contact you about this payment.')
    expect(cancellationEligibility({ start_time: '2026-09-18T11:59:59Z', status: 'confirmed' }, now).reason)
      .toBe('Só é possível cancelar até 24 horas antes do início.')
  })

  it('formatBookingCost speaks English when asked', () => {
    expect(formatBookingCost({ payment_method: 'package', duration_hours: 3, total_amount: 33, package_hours_used: 3 }, 'en')).toBe('3h from the pack')
    expect(formatBookingCost({ payment_method: 'package', duration_hours: 12, total_amount: 132, package_hours_used: 11 }, 'en')).toBe('11h from the pack + 1h to settle')
    expect(formatBookingCost({ payment_method: 'mixed', duration_hours: 3, total_amount: 11, package_hours_used: 2 }, 'en')).toMatch(/^2h from the pack \+ 11,00\s€$/)
    expect(formatBookingCost({ payment_method: 'manual', duration_hours: 2, total_amount: 22 }, 'en')).toBe('Paid on site')
    expect(formatBookingCost({ payment_method: 'hourly', duration_hours: 2, total_amount: 22 }, 'en')).toMatch(/^22,00\s€$/)
  })

  it('packSplitLine keeps the Portuguese line by default and follows the locale when given', () => {
    const debit = { purchase_id: 'p-1', hours: 2, package_name: null, expires_at: '2026-10-03T12:00:00Z' }
    expect(packSplitLine(debit)).toBe('2h · Pack · expira 3 out 2026')
    expect(packSplitLine(debit, 'en')).toBe('2h · Pack · expires 3 Oct 2026')
    expect(packSplitLines([{ ...debit, package_name: 'Pack 10h', expires_at: null }], 'en')).toEqual(['2h · Pack 10h'])
  })

  it('formatDate and formatDateShort take the month names from the locale', () => {
    expect(formatDate('2026-10-03T12:30:00Z')).toMatch(/^3 de outubro de 2026, \d\d:\d\d$/)
    expect(formatDate('2026-10-03T12:30:00Z', 'en')).toMatch(/^3 October 2026, \d\d:\d\d$/)
    expect(formatDateShort('2026-10-03T12:30:00Z', 'en')).toMatch(/^03\/10\/2026 \d\d:\d\d$/)
    expect(dateFnsLocale('en').code).toBe('en-GB')
    expect(dateFnsLocale('pt').code).toBe('pt')
  })

  it('fillTemplate replaces every placeholder the way t() does', () => {
    expect(fillTemplate('{hours} do pack + {hours}', { hours: '2h' })).toBe('2h do pack + 2h')
    expect(fillTemplate('no placeholders', { hours: 1 })).toBe('no placeholders')
  })
})
