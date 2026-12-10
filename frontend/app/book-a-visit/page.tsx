import { VisitPage } from '@/components/visit/VisitPage'
import { adoptedLocale } from './visitLocale'

/** "Book a visit" (U08): the page of `/agendar-visita`, English by default. */
export default function BookAVisitPage() {
  return <VisitPage adoptLocale={adoptedLocale()} />
}
