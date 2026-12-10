import { cookies } from 'next/headers'
import { LOCALE_COOKIE, isLocale, type Locale } from '@/lib/i18n/locale'

/**
 * The English route's language for someone who has not chosen one (U08): a
 * visitor who followed a link to `/book-a-visit` and has no locale cookie
 * reads the page in English; a choice already made — either one — stands.
 */
export function adoptedLocale(): Locale | undefined {
  return isLocale(cookies().get(LOCALE_COOKIE)?.value) ? undefined : 'en'
}
