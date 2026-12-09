import type { Locale } from '@/lib/i18n/locale'

// U08: "Agendar visita / Book a visit". The app has no locale-prefixed
// routes — the language is the visitor's cookie — so the page lives on one
// route per language and a link goes to the one that reads right in the
// language the visitor is using. Both routes render the same page.
//
// Kept free of everything but these strings: the hero, "Como Funciona" and
// the footer import it, and they are in the landing's graph.
export const VISIT_ROUTES: Record<Locale, string> = {
  pt: '/agendar-visita',
  en: '/book-a-visit',
}

export function visitPath(locale: Locale): string {
  return VISIT_ROUTES[locale]
}
