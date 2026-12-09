import type { Metadata } from 'next'
import { getServerLocale } from '@/lib/i18n/server'
import { VISIT_COPY } from '@/components/visit/copy'
import { adoptedLocale } from './visitLocale'

// U08: the tab title in the language the page is shown in.
export function generateMetadata(): Metadata {
  return { title: VISIT_COPY[adoptedLocale() ?? getServerLocale()].title }
}

export default function BookAVisitLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>
}
