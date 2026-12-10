import type { Locale } from '@/lib/i18n/locale'
import type { Space } from '@/types'

/**
 * A space's and a room's tags are rows an operator types in Portuguese (the
 * admin's "Comodidades"), so they have no catalog key. These are the English
 * names of the tags this product itself writes — today's set and the ones
 * its earlier defaults wrote; anything else is shown as typed (U04).
 */
const EN: Record<string, string> = {
  'Wi-Fi': 'Wi-Fi',
  WiFi: 'Wi-Fi',
  'Poltronas confortáveis': 'Comfortable armchairs',
  'Secretária': 'Desk',
  'Mesa de trabalho': 'Desk',
  'Luz natural': 'Natural light',
  'Quadro branco': 'Whiteboard',
  'Ecrã': 'Screen',
  'Café': 'Coffee',
  Impressora: 'Printer',
}

export function amenityLabel(tag: string, locale: Locale): string {
  return locale === 'en' ? (EN[tag.trim()] ?? tag) : tag
}

/** The space's description in the reader's language; Portuguese when it has no English text. */
export function spaceDescription(space: Pick<Space, 'description' | 'description_en'>, locale: Locale): string | null {
  return (locale === 'en' && space.description_en) || space.description || null
}
