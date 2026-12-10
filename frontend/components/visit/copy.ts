import type { Locale } from '@/lib/i18n/locale'
import type { VisitDay, VisitTime } from '@/types'

// U08: the wording of "Agendar visita / Book a visit", both languages, next
// to the page instead of in the global catalogs. The Portuguese catalog is
// bundled into every page (lib/i18n/registry.ts) and the landing has about
// 3 KB of JavaScript budget left (perf-budget.json, D25): a page's worth of
// strings belongs in the page's own chunk. Only the three links that lead
// here are catalog keys.

export const VISIT_DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'] as const satisfies readonly VisitDay[]
// The three parts of the day, inside the 08:00–22:00 the space is open.
export const VISIT_TIMES = ['morning', 'afternoon', 'evening'] as const satisfies readonly VisitTime[]

export const VISIT_LIMITS = { name: 120, profession: 120, phone: 30, message: 2000 } as const

/** The policy that exists today: the static site's (Portuguese). */
export const PRIVACY_URL = 'https://flowspace.pt/privacidade.html'

export type VisitCopy = {
  title: string
  lead: string
  contractNote: string
  fields: {
    name: string
    email: string
    emailPlaceholder: string
    phone: string
    phonePlaceholder: string
    profession: string
    professionPlaceholder: string
    days: string
    daysHint: string
    times: string
    timesHint: string
    message: string
    messagePlaceholder: string
    optional: string
    consent: string
    privacyLink: string
  }
  days: Record<VisitDay, string>
  times: Record<VisitTime, string>
  submit: string
  submitting: string
  errors: {
    name: string
    email: string
    phone: string
    profession: string
    message: string
    consent: string
    session: string
    invalid: string
    generic: string
  }
  success: {
    title: string
    reference: string
    body: string
    rooms: string
    home: string
  }
}

const pt: VisitCopy = {
  title: 'Agendar visita',
  lead: 'Quer conhecer o espaço antes de reservar? As visitas são feitas por marcação: indique os dias e o período que prefere e entramos em contacto para combinar a hora.',
  contractNote: 'A primeira reserva requer um contrato, que tratamos consigo durante a visita ou logo a seguir.',
  fields: {
    name: 'Nome',
    email: 'Email',
    emailPlaceholder: 'nome@example.com',
    phone: 'Telefone',
    phonePlaceholder: '912 345 678',
    profession: 'Profissão ou área de atuação',
    professionPlaceholder: 'ex.: Psicologia clínica',
    days: 'Dias preferidos',
    daysHint: 'Pode escolher vários.',
    times: 'Período preferido',
    timesHint: 'Entre as 08:00 e as 22:00.',
    message: 'Mensagem',
    messagePlaceholder: 'Alguma pergunta, ou algo que devamos saber?',
    optional: 'opcional',
    consent: 'Autorizo o FlowSpace a usar estes dados para me contactar sobre a visita.',
    privacyLink: 'Política de privacidade',
  },
  days: {
    monday: 'Segunda',
    tuesday: 'Terça',
    wednesday: 'Quarta',
    thursday: 'Quinta',
    friday: 'Sexta',
    saturday: 'Sábado',
    sunday: 'Domingo',
  },
  times: {
    morning: 'Manhã (08:00–12:00)',
    afternoon: 'Tarde (12:00–18:00)',
    evening: 'Noite (18:00–22:00)',
  },
  submit: 'Pedir visita',
  submitting: 'A enviar…',
  errors: {
    name: 'Indique o seu nome.',
    email: 'Indique um email válido.',
    phone: 'Indique um número de telefone válido.',
    profession: 'Indique a sua profissão ou área de atuação.',
    message: 'No máximo {max} caracteres.',
    consent: 'Para enviar o pedido, é necessário dar esta autorização.',
    session: 'A sua sessão expirou. Entre de novo e volte a enviar o pedido.',
    invalid: 'Verifique os campos e tente novamente.',
    generic: 'Não foi possível enviar o pedido. Tente novamente daqui a pouco.',
  },
  success: {
    title: 'Pedido enviado',
    reference: 'Referência',
    body: 'Enviámos uma confirmação para {email}. Entramos em contacto, por email ou telefone, para combinar o dia e a hora da visita.',
    rooms: 'Ver salas',
    home: 'Voltar ao início',
  },
}

const en: VisitCopy = {
  title: 'Book a visit',
  lead: 'Would you like to see the space before booking? Visits are by appointment: tell us which days and time of day suit you and we will get in touch to agree a time.',
  contractNote: 'Your first reservation requires a contract, which we arrange with you at or after the visit.',
  fields: {
    name: 'Name',
    email: 'Email',
    emailPlaceholder: 'name@example.com',
    phone: 'Phone',
    phonePlaceholder: '+351 912 345 678',
    profession: 'Profession or area of practice',
    professionPlaceholder: 'e.g. Clinical psychology',
    days: 'Preferred days',
    daysHint: 'You can pick several.',
    times: 'Preferred time of day',
    timesHint: 'Between 08:00 and 22:00.',
    message: 'Message',
    messagePlaceholder: 'Any question, or anything we should know?',
    optional: 'optional',
    consent: 'I agree that FlowSpace may use these details to contact me about the visit.',
    privacyLink: 'Privacy policy',
  },
  days: {
    monday: 'Monday',
    tuesday: 'Tuesday',
    wednesday: 'Wednesday',
    thursday: 'Thursday',
    friday: 'Friday',
    saturday: 'Saturday',
    sunday: 'Sunday',
  },
  times: {
    morning: 'Morning (08:00–12:00)',
    afternoon: 'Afternoon (12:00–18:00)',
    evening: 'Evening (18:00–22:00)',
  },
  submit: 'Request a visit',
  submitting: 'Sending…',
  errors: {
    name: 'Please enter your name.',
    email: 'Please enter a valid email address.',
    phone: 'Please enter a valid phone number.',
    profession: 'Please enter your profession or area of practice.',
    message: 'At most {max} characters.',
    consent: 'To send the request, you need to give this permission.',
    session: 'Your session has expired. Sign in again and resend the request.',
    invalid: 'Please check the fields and try again.',
    generic: 'We could not send your request. Please try again in a moment.',
  },
  success: {
    title: 'Request sent',
    reference: 'Reference',
    body: 'We sent a confirmation to {email}. We will get in touch, by email or phone, to agree the day and time of your visit.',
    rooms: 'View rooms',
    home: 'Back to home',
  },
}

export const VISIT_COPY: Record<Locale, VisitCopy> = { pt, en }
