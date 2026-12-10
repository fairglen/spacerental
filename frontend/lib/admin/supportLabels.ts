import type { SupportRequestRow, VisitDay, VisitTime } from '@/types'

// U08: a visit request ("Agendar visita") is an inbox row of category
// `other` that says what it is in its context. The inbox names it for what
// it is instead of "Outro"; the operator pages are Portuguese.
export const VISIT_LABEL = 'Visita'

export function isVisitRequest(request: Pick<SupportRequestRow, 'context'>): boolean {
  return request.context.kind === 'visit'
}

export const VISIT_DAY_LABELS: Record<VisitDay, string> = {
  monday: 'segunda-feira',
  tuesday: 'terça-feira',
  wednesday: 'quarta-feira',
  thursday: 'quinta-feira',
  friday: 'sexta-feira',
  saturday: 'sábado',
  sunday: 'domingo',
}

export const VISIT_TIME_LABELS: Record<VisitTime, string> = {
  morning: 'Manhã (08:00–12:00)',
  afternoon: 'Tarde (12:00–18:00)',
  evening: 'Noite (18:00–22:00)',
}

/** "segunda-feira, quarta-feira", or "sem preferência" for none. */
export function listedOrNone<T extends string>(values: T[] | undefined, labels: Record<T, string>): string {
  return values && values.length > 0 ? values.map((value) => labels[value] ?? value).join(', ') : 'sem preferência'
}
