import { afterEach, describe, it, expect } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { ValueProps } from '@/components/landing/ValueProps'
import { resetLocaleForTests, setLocale, t } from '@/lib/i18n'

const KEYS = ['equipped', 'booking', 'autonomy', 'pricing'] as const

// U04: four cards in the owner's order — the wording itself lives in the
// catalogs and is not pinned here.
describe('ValueProps', () => {
  afterEach(() => resetLocaleForTests())

  it('renders four cards in order, each with an icon, a title and a line of text', () => {
    render(<ValueProps />)
    const cards = within(screen.getByTestId('value-props')).getAllByRole('listitem')
    expect(cards).toHaveLength(4)
    cards.forEach((card, i) => {
      expect(within(card).getByRole('heading', { level: 3 })).toHaveTextContent(t(`valueProps.${KEYS[i]}_title`))
      expect(card).toHaveTextContent(t(`valueProps.${KEYS[i]}_desc`))
      // Decorative: the title says what the card is.
      expect(card.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
    })
  })

  it('lays them out one, two and four across, stretched to one height per row', () => {
    render(<ValueProps />)
    const grid = screen.getByTestId('value-props')
    expect(grid).toHaveClass('grid', 'grid-cols-1', 'sm:grid-cols-2', 'lg:grid-cols-4')
    // No self-alignment on the grid: its rows stretch the cards.
    expect(grid.className).not.toMatch(/items-(start|center|end)/)
    within(grid).getAllByRole('listitem').forEach((card) => expect(card).toHaveClass('h-full'))
  })

  it('follows the locale', () => {
    setLocale('en')
    render(<ValueProps />)
    const titles = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(titles).toEqual(KEYS.map((key) => t(`valueProps.${key}_title`)))
    expect(titles).toHaveLength(4)
    expect(new Set(titles).size).toBe(4)
  })
})
