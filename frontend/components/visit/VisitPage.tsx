'use client'
import { useEffect, useState } from 'react'
import { FileSignature } from 'lucide-react'
import { Navbar } from '@/components/layout/Navbar'
import { Footer } from '@/components/layout/Footer'
import { VisitForm } from '@/components/visit/VisitForm'
import { VISIT_COPY } from '@/components/visit/copy'
import { useLocale, type Locale } from '@/lib/i18n'

/**
 * "Agendar visita / Book a visit" (U08): the page behind both routes.
 *
 * `adoptLocale` is how the English route speaks English to someone who has
 * never chosen a language (app/book-a-visit/page.tsx): the page renders in
 * it from the first paint and then makes it the visitor's choice, so the
 * navbar, the footer and every later page follow. Once the store has it —
 * or the visitor picks another language — the switcher is in charge again.
 */
export function VisitPage({ adoptLocale }: { adoptLocale?: Locale }) {
  const [storeLocale, setLocale] = useLocale()
  const [adopting, setAdopting] = useState(adoptLocale !== undefined)
  useEffect(() => {
    if (adoptLocale) setLocale(adoptLocale)
    // Once, on arrival: after that the switcher decides.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  useEffect(() => {
    if (adopting && storeLocale === adoptLocale) setAdopting(false)
  }, [adopting, storeLocale, adoptLocale])
  const locale = adopting && adoptLocale ? adoptLocale : storeLocale
  const copy = VISIT_COPY[locale]

  return (
    <>
      <Navbar />
      {/* While adopting, the document's `lang` is still the default's. */}
      <main lang={adopting ? adoptLocale : undefined} className="min-h-screen bg-background">
        <div className="border-b border-border bg-white py-10">
          <div className="mx-auto max-w-3xl px-4 sm:px-6 lg:px-8">
            <h1 className="text-3xl font-bold text-foreground">{copy.title}</h1>
            <p className="mt-3 text-muted-foreground">{copy.lead}</p>
          </div>
        </div>
        <div className="mx-auto max-w-3xl space-y-6 px-4 py-10 sm:px-6 lg:px-8">
          <p data-testid="visit-contract-note" className="flex items-start gap-3 rounded-xl border border-primary/30 bg-accent px-4 py-3 text-sm text-foreground">
            <FileSignature className="mt-0.5 h-5 w-5 shrink-0 text-primary" aria-hidden />
            <span>{copy.contractNote}</span>
          </p>
          <VisitForm locale={locale} />
        </div>
      </main>
      <Footer />
    </>
  )
}
