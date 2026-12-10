import type { Metadata } from 'next'
import { getServerLocale } from '@/lib/i18n/server'
import { VISIT_COPY } from '@/components/visit/copy'

// U08: the tab title follows the locale cookie, like the page.
export function generateMetadata(): Metadata {
  return { title: VISIT_COPY[getServerLocale()].title }
}

export default function AgendarVisitaLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>
}
