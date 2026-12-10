'use client'
import Link from 'next/link'
import { useSession } from 'next-auth/react'
import { MapPin, Mail } from 'lucide-react'
import { BrandLogo } from '@/components/layout/BrandLogo'
import { useLocale, useT } from '@/lib/i18n'
import { visitPath } from '@/lib/visit'
import { useHelp } from '@/components/help/HelpProvider'
import { CONTACT_EMAIL, contactMailto } from '@/lib/contact'
import { useSingleSpace } from '@/lib/hooks/useSingleSpace'
import { SpaceModeText } from '@/components/spaces/SpaceModeText'
import { browseHref } from '@/lib/navigation'

export function Footer() {
  const t = useT()
  const [locale] = useLocale()
  const { status } = useSession()
  const { openHelp } = useHelp()
  // The footer names a city only when there is exactly one space to name;
  // nothing is shown until that is known, so a place never appears and changes.
  const { mode, space } = useSingleSpace()
  const city = mode === 'single' ? space?.city?.trim() : null
  const location = mode === 'loading' ? '' : city ? t('footer.location_city', { city }) : t('footer.location')
  return (
    <footer className="bg-foreground text-white">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-12">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
          <div>
            <Link href="/" className="inline-flex items-center mb-4 text-white" aria-label={t('brand.name')}>
              <BrandLogo height={24} />
            </Link>
            <p className="text-sm text-gray-400 max-w-xs">
              {t('footer.tagline')}
            </p>
          </div>
          <div>
            <h3 className="font-semibold mb-4 text-primary-light">{t('footer.links_heading')}</h3>
            <ul className="space-y-2 text-sm text-gray-400">
              <li>
                <Link href={browseHref(mode)} className="hover:text-white transition-colors">
                  <SpaceModeText single="footer.rooms" multi="footer.spaces" skeletonClassName="bg-gray-700" />
                </Link>
              </li>
              <li>
                <Link href="/#como-funciona" className="hover:text-white transition-colors">
                  {t('footer.how_it_works')}
                </Link>
              </li>
              <li>
                <Link href="/#precos" className="hover:text-white transition-colors">
                  {t('footer.pricing')}
                </Link>
              </li>
              <li>
                <Link href={visitPath(locale)} className="hover:text-white transition-colors">
                  {t('footer.visit')}
                </Link>
              </li>
              <li>
                <button type="button" onClick={() => openHelp()} className="hover:text-white transition-colors">
                  {t('footer.help')}
                </button>
              </li>
              <li>
                {status === 'authenticated' ? (
                  <Link href="/dashboard" className="hover:text-white transition-colors">
                    {t('footer.my_bookings')}
                  </Link>
                ) : (
                  <Link href="/sign-in" className="hover:text-white transition-colors">
                    {t('footer.sign_in')}
                  </Link>
                )}
              </li>
            </ul>
          </div>
          <div>
            <h3 className="font-semibold mb-4 text-primary-light">{t('footer.contact_heading')}</h3>
            <ul className="space-y-2 text-sm text-gray-400">
              <li className="flex items-center gap-2">
                <MapPin className="h-4 w-4" /> <span data-testid="footer-location">{location}</span>
              </li>
              <li className="flex items-center gap-2">
                <Mail className="h-4 w-4" />
                <a href={contactMailto()} className="hover:text-white transition-colors">
                  {CONTACT_EMAIL}
                </a>
              </li>
            </ul>
          </div>
        </div>
        <div className="mt-8 pt-8 border-t border-gray-700 text-center text-sm text-gray-500">
          {t('footer.copyright', { year: new Date().getFullYear(), brand: t('brand.name') })}
        </div>
      </div>
    </footer>
  )
}
