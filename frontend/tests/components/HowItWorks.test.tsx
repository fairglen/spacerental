import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { HowItWorks } from '@/components/landing/HowItWorks'
import { resetLocaleForTests, setLocale, t } from '@/lib/i18n'

beforeEach(() => resetLocaleForTests())

// U08: "Como Funciona" is one of the three ways into "Agendar visita".
describe('HowItWorks', () => {
  it('keeps its four steps and offers a visit under them, on the route of the language in use', () => {
    const { unmount } = render(<HowItWorks />)
    expect(screen.getAllByRole('heading', { level: 3 })).toHaveLength(4)
    const visit = screen.getByTestId('how-it-works-visit')
    expect(visit).toHaveTextContent(t('howItWorks.visit_prompt'))
    expect(within(visit).getByRole('link', { name: t('howItWorks.visit_cta') })).toHaveAttribute('href', '/agendar-visita')
    // After the steps, not among them.
    const lastStep = screen.getAllByRole('heading', { level: 3 })[3]
    expect(lastStep.compareDocumentPosition(visit) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    unmount()

    setLocale('en')
    render(<HowItWorks />)
    expect(screen.getByRole('link', { name: 'Book a visit' })).toHaveAttribute('href', '/book-a-visit')
  })
})
