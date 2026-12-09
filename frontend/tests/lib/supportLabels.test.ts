import { describe, it, expect } from 'vitest'
import { VISIT_DAY_LABELS, VISIT_TIME_LABELS, isVisitRequest, listedOrNone } from '@/lib/admin/supportLabels'

// U08: how the operator's inbox reads a visit request's context.
describe('supportLabels', () => {
  it('a request is a visit only when its context says so', () => {
    expect(isVisitRequest({ context: { kind: 'visit' } })).toBe(true)
    expect(isVisitRequest({ context: {} })).toBe(false)
    expect(isVisitRequest({ context: { page_url: 'http://localhost:3000/agendar-visita' } })).toBe(false)
  })

  it('lists the chosen days and times in Portuguese, and says when there is no preference', () => {
    expect(listedOrNone(['monday', 'saturday'], VISIT_DAY_LABELS)).toBe('segunda-feira, sábado')
    expect(listedOrNone(['evening'], VISIT_TIME_LABELS)).toBe('Noite (18:00–22:00)')
    expect(listedOrNone([], VISIT_DAY_LABELS)).toBe('sem preferência')
    expect(listedOrNone(undefined, VISIT_TIME_LABELS)).toBe('sem preferência')
  })
})
