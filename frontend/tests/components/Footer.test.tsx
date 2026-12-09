import { describe, it, expect } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { Footer } from '@/components/layout/Footer'
import { resetLocaleForTests, setLocale, t } from '@/lib/i18n'
import { CONTACT_EMAIL } from '@/lib/contact'

describe('Footer navigation', () => {
  it('preserves destinations for translated links', () => {
    render(<Footer />)
    for (const [key, href] of [
      ['footer.spaces', '/spaces'],
      ['footer.how_it_works', '/#como-funciona'],
      ['footer.pricing', '/#precos'],
      ['footer.sign_in', '/sign-in'],
    ]) {
      expect(screen.getByRole('link', { name: t(key) })).toHaveAttribute('href', href)
    }
  })

  it('links to "Agendar visita" on the route of the language in use (U08)', () => {
    resetLocaleForTests()
    const { unmount } = render(<Footer />)
    expect(screen.getByRole('link', { name: t('footer.visit') })).toHaveAttribute('href', '/agendar-visita')
    unmount()
    setLocale('en')
    render(<Footer />)
    expect(screen.getByRole('link', { name: 'Book a visit' })).toHaveAttribute('href', '/book-a-visit')
    resetLocaleForTests()
  })

  it('names the brand from the catalog in the copyright line and shows the lockup in white (W02, B50)', () => {
    render(<Footer />)
    const link = screen.getByRole('link', { name: t('brand.name') })
    expect(link).toHaveAttribute('href', '/')
    expect(link.className).toContain('text-white')
    const logo = within(link).getByRole('img', { name: 'FlowSpace' })
    expect(logo).toHaveAttribute('height', '24')
    expect(logo.querySelector('use')).toHaveAttribute('href', '/brand/logo-horizontal.svg#lockup')
    expect(
      screen.getByText(t('footer.copyright', { year: new Date().getFullYear(), brand: t('brand.name') }))
    ).toBeInTheDocument()
    expect(screen.queryByText(/espa[cç]ohora/i)).not.toBeInTheDocument()
  })

  it('links the contact address from the single source (C09)', () => {
    render(<Footer />)
    expect(screen.getByRole('link', { name: CONTACT_EMAIL })).toHaveAttribute('href', `mailto:${CONTACT_EMAIL}`)
  })
})
