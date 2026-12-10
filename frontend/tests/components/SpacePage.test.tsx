import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import SpacePage from '@/app/spaces/[id]/page'
import { spacesApi } from '@/lib/api'
import { resetLocaleForTests, setLocale } from '@/lib/i18n'
import type { Room, Space } from '@/types'

vi.mock('@/components/layout/Navbar', () => ({ Navbar: () => null }))
vi.mock('@/components/layout/Footer', () => ({ Footer: () => null }))
vi.mock('@/components/booking/BookingCalendar', () => ({
  BookingCalendar: () => <div data-testid="calendar" />,
}))
vi.mock('@/components/booking/BookingModal', () => ({ BookingModal: () => null }))
vi.mock('@/lib/api', () => ({ spacesApi: { get: vi.fn() } }))

const space: Space = {
  id: 's-1', org_id: 'org-1', name: 'Espaço Calmo', description: '', address: 'Rua', city: 'Lisboa',
  images: [], amenities: [], is_active: true, created_at: '',
}
const roomA: Room = {
  id: 'r-a', space_id: 's-1', org_id: 'org-1', name: 'Sala Calma', description: '', capacity: 4,
  hourly_rate: 11, images: [], amenities: [], color: '#A8D5BA', is_active: true,
}
const roomB: Room = { ...roomA, id: 'r-b', name: 'Sala Brisa' }

let reducedMotion = false
const scrollIntoView = vi.fn()

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <SpacePage params={{ id: 's-1' }} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  reducedMotion = false
  Element.prototype.scrollIntoView = scrollIntoView
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: query.includes('prefers-reduced-motion') && reducedMotion,
    media: query, onchange: null, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    addListener: vi.fn(), removeListener: vi.fn(), dispatchEvent: vi.fn(),
  }))
  vi.mocked(spacesApi.get).mockResolvedValue({ space, rooms: [roomA, roomB] })
})

describe('Space page — selecting a room (B27)', () => {
  it('scrolls the calendar into view and focuses its heading', async () => {
    renderPage()
    const buttons = await screen.findAllByRole('button', { name: /Reservar Esta Sala/i })
    fireEvent.click(buttons[1])
    const heading = await screen.findByRole('heading', { name: /Disponibilidade — Sala Brisa/ })
    await waitFor(() => expect(document.activeElement).toBe(heading))
    expect(scrollIntoView).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'smooth' }))
  })

  it('does not animate when the user prefers reduced motion', async () => {
    reducedMotion = true
    renderPage()
    fireEvent.click((await screen.findAllByRole('button', { name: /Reservar Esta Sala/i }))[0])
    await screen.findByRole('heading', { name: /Disponibilidade — Sala Calma/ })
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalled())
    expect(scrollIntoView).not.toHaveBeenCalledWith(expect.objectContaining({ behavior: 'smooth' }))
  })

  it('marks the selected room card and only that one', async () => {
    renderPage()
    const buttons = await screen.findAllByRole('button', { name: /Reservar Esta Sala/i })
    expect(buttons.map((b) => b.getAttribute('aria-pressed'))).toEqual(['false', 'false'])
    fireEvent.click(buttons[0])
    await waitFor(() => expect(buttons[0]).toHaveAttribute('aria-pressed', 'true'))
    expect(buttons[1]).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByText(/Sala selecionada/i)).toBeVisible()
  })
})

// U07: "Salas" in the menu is /spaces#salas, and the heading it names only
// exists once the rooms have loaded.
describe('Space page — arriving on #salas (U07)', () => {
  afterEach(() => window.history.replaceState(null, '', '/'))

  it('lands on the rooms heading once the rooms are there', async () => {
    window.history.replaceState(null, '', '/spaces/s-1#salas')
    renderPage()
    expect(scrollIntoView).not.toHaveBeenCalled()
    const heading = await screen.findByRole('heading', { name: 'Salas Disponíveis' })
    expect(heading).toHaveAttribute('id', 'salas')
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalledWith({ block: 'start' }))
    expect(scrollIntoView.mock.instances[0]).toBe(heading)
    expect(document.activeElement).toBe(heading)
  })

  it('stays where it is without the hash', async () => {
    renderPage()
    await screen.findByRole('heading', { name: 'Salas Disponíveis' })
    expect(scrollIntoView).not.toHaveBeenCalled()
  })
})

describe('Space page — location header (C10)', () => {
  it('shows the address through SpaceLocation, with directions', async () => {
    vi.mocked(spacesApi.get).mockResolvedValue({
      space: { ...space, address: 'R. 12 de Julho de 1997 5, Loja 1', postal_code: '2745-841', city: 'Queluz', latitude: 38.755723, longitude: -9.279799 },
      rooms: [roomA],
    })
    renderPage()
    expect(await screen.findByText('2745-841 Queluz')).toBeVisible()
    expect(screen.getByRole('link', { name: /como chegar/i })).toHaveAttribute('href', expect.stringContaining('destination=38.755723,-9.279799'))
  })

  it('prints no "null" for a space whose address was never filled in', async () => {
    vi.mocked(spacesApi.get).mockResolvedValue({
      space: { ...space, address: null as unknown as string, city: null as unknown as string },
      rooms: [roomA],
    })
    renderPage()
    const heading = await screen.findByRole('heading', { name: 'Espaço Calmo' })
    expect(heading.parentElement?.textContent).not.toMatch(/null|undefined/)
  })
})

// B65: the rooms page in English — the list heading, the calendar heading and
// its help line, with the catalog's existing blocks following along.
describe('Space page in English', () => {
  afterEach(() => resetLocaleForTests())

  it('titles the rooms, the calendar and its help in English', async () => {
    setLocale('en')
    renderPage()
    const buttons = await screen.findAllByRole('button', { name: 'Book This Room' })
    expect(screen.getByRole('heading', { name: 'Available Rooms' })).toBeVisible()
    expect(screen.getByRole('region', { name: 'Where we are' })).toBeVisible()
    fireEvent.click(buttons[1])
    expect(await screen.findByRole('heading', { name: 'Availability — Sala Brisa' })).toBeVisible()
    expect(screen.getByTestId('calendar-help')).toHaveTextContent('Click a free hour to book 1 hour, or drag to book several in a row.')
    expect(screen.getByText('Selected room')).toBeVisible()
    expect(document.body.textContent).not.toMatch(/Reservar|Comprar|Os meus|Não tem|Entrar|Disponibilidade/)
  })

  // U04: the venue's description and the tags are rows, not catalog keys.
  it('shows the English description and names the known tags in English', async () => {
    vi.mocked(spacesApi.get).mockResolvedValue({
      space: { ...space, description: 'Salas equipadas.\nUm espaço partilhado.', description_en: 'Fully equipped rooms.\nA shared space.', amenities: ['Wi-Fi'] },
      rooms: [{ ...roomA, amenities: ['Poltronas confortáveis', 'Secretária', 'Marquesa'] }],
    })
    setLocale('en')
    renderPage()
    await screen.findByRole('button', { name: 'Book This Room' })
    const description = screen.getByText(/Fully equipped rooms\./)
    expect(description).toHaveTextContent('A shared space.')
    // Two paragraphs typed as one text: the line break is kept.
    expect(description).toHaveClass('whitespace-pre-line')
    expect(screen.queryByText(/Salas equipadas/)).not.toBeInTheDocument()
    expect(screen.getByText('Comfortable armchairs')).toBeVisible()
    expect(screen.getByText('Desk')).toBeVisible()
    // A tag the app has no English name for is shown as the operator typed it.
    expect(screen.getByText('Marquesa')).toBeVisible()
  })

  it('falls back to the Portuguese description when the space has no English one', async () => {
    vi.mocked(spacesApi.get).mockResolvedValue({ space: { ...space, description: 'Salas equipadas.' }, rooms: [roomA] })
    setLocale('en')
    renderPage()
    await screen.findByRole('button', { name: 'Book This Room' })
    expect(screen.getByText('Salas equipadas.')).toBeVisible()
  })
})

// V03: photos instead of descriptions. The field stays in the API and the
// admin form (as internal notes); customers never see it.
describe('room description is not shown to customers (V03)', () => {
  it('a room card renders name, price, capacity and amenities but not the description', async () => {
    const { RoomCard } = await import('@/components/spaces/RoomCard')
    render(<RoomCard room={{ ...roomA, description: 'Chave no armário 2', amenities: ['WiFi'] }} href="/spaces?room=r-a" />)
    expect(screen.getByText('Sala Calma')).toBeInTheDocument()
    expect(screen.getByText('WiFi')).toBeInTheDocument()
    expect(screen.queryByText('Chave no armário 2')).toBeNull()
  })
})
