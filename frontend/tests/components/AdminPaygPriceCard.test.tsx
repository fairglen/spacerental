import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AxiosError, AxiosHeaders } from 'axios'
import { adminApi } from '@/lib/api'
import type { Api } from '@/lib/api'
import { ToastProvider } from '@/components/ui/toast'
import { PaygPriceCard } from '@/components/admin/PaygPriceCard'
import AdminPackagesPage from '@/app/admin/packages/page'

// U05 — "Preço avulso" on Admin → Pacotes: one price per organisation,
// validated before it is sent, confirmed before it is saved.

vi.mock('next-auth/react', () => ({ useSession: () => ({ data: { accessToken: 'jwt' }, status: 'authenticated' }) }))
vi.mock('@/contexts/OrgContext', () => ({ useOrg: () => ({ currentOrgId: 'org-1', currentMembership: { org_id: 'org-1', role: 'admin' }, memberships: [], isLoading: false }) }))
vi.mock('@/lib/hooks/useApi', () => ({ useApi: () => ({}) }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), back: vi.fn() }),
  usePathname: () => '/admin/packages',
  useSearchParams: () => new URLSearchParams(),
}))
vi.mock('@/lib/api', () => ({ adminApi: { getPricing: vi.fn(), updatePricing: vi.fn(), getPackages: vi.fn() } }))

const api = {} as Api
const priced = { hourly_rate: 11, currency: 'EUR', room_rates: [11] }

function http(status: number, detail: unknown): AxiosError {
  return new AxiosError('x', String(status), undefined, undefined, { status, statusText: 'x', data: { detail }, headers: {}, config: { headers: new AxiosHeaders() } })
}

function renderCard(ui: React.ReactElement = <PaygPriceCard api={api} enabled orgId="org-1" />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  render(<QueryClientProvider client={client}><ToastProvider>{ui}</ToastProvider></QueryClientProvider>)
  return { invalidate }
}

async function typePrice(user: ReturnType<typeof userEvent.setup>, value: string) {
  const field = screen.getByLabelText('Preço por hora (€)')
  await user.clear(field)
  if (value) await user.type(field, value)
  await user.click(screen.getByRole('button', { name: 'Guardar preço' }))
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(adminApi.getPricing).mockResolvedValue(priced)
  vi.mocked(adminApi.getPackages).mockResolvedValue([])
})

describe('Preço avulso (U05)', () => {
  it('shows the price in force and has nothing to save until it is changed', async () => {
    renderCard()
    const field = await screen.findByLabelText('Preço por hora (€)')
    await waitFor(() => expect(field).toHaveValue('11,00'))
    expect(screen.getByRole('button', { name: 'Guardar preço' })).toBeDisabled()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('asks before saving, then sends the amount as a decimal string and refreshes the rooms', async () => {
    vi.mocked(adminApi.updatePricing).mockResolvedValue({ hourly_rate: 12.5, currency: 'EUR', room_rates: [12.5] })
    const user = userEvent.setup()
    const { invalidate } = renderCard()
    await waitFor(() => expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('11,00'))
    await typePrice(user, '12,5')

    // Nothing is sent until the operator confirms what is about to change.
    expect(adminApi.updatePricing).not.toHaveBeenCalled()
    const dialog = await screen.findByRole('dialog', { name: 'Alterar o preço avulso' })
    expect(dialog).toHaveTextContent(/passa de 11,00\s€ para 12,50\s€ em todas as salas/)
    expect(dialog).toHaveTextContent('As reservas já feitas e os packs já comprados ficam como estão.')
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar o novo preço' }))

    await waitFor(() => expect(adminApi.updatePricing).toHaveBeenCalledWith('12.50', api))
    expect(await screen.findByText('Preço avulso guardado.')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('12,50'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    // The rooms carry the price: the operator's lists and the public pages.
    const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey))
    expect(keys).toEqual(expect.arrayContaining(['["admin","rooms"]', '["admin","spaces"]', '["spaces"]', '["space"]']))
  })

  it('cancelling the confirmation sends nothing and keeps what was typed', async () => {
    const user = userEvent.setup()
    renderCard()
    await waitFor(() => expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('11,00'))
    await typePrice(user, '14')
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(adminApi.updatePricing).not.toHaveBeenCalled()
    expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('14')
  })

  it.each([
    ['', 'Indique o preço de uma hora.'],
    ['0', 'O preço tem de ser superior a zero.'],
    ['-3', 'Indique um valor em euros, por exemplo 12,50.'],
    ['12,345', 'No máximo duas casas decimais (cêntimos).'],
    ['doze', 'Indique um valor em euros, por exemplo 12,50.'],
  ])('refuses %j before any request: %s', async (typed, message) => {
    const user = userEvent.setup()
    renderCard()
    await waitFor(() => expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('11,00'))
    await typePrice(user, typed)
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(screen.getByLabelText('Preço por hora (€)')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(adminApi.updatePricing).not.toHaveBeenCalled()
  })

  it('an organisation whose rooms have different prices is told so, and what saving will do', async () => {
    vi.mocked(adminApi.getPricing).mockResolvedValue({ hourly_rate: null, currency: 'EUR', room_rates: [12, 15, 18] })
    vi.mocked(adminApi.updatePricing).mockResolvedValue({ hourly_rate: 15, currency: 'EUR', room_rates: [15] })
    const user = userEvent.setup()
    renderCard()
    const notice = await screen.findByRole('status')
    expect(notice).toHaveTextContent(/as salas têm preços diferentes \(12,00\s€, 15,00\s€ e 18,00\s€ por hora\) e cada uma cobra o seu/)
    expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('')

    await typePrice(user, '15')
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent(/Uma hora avulsa passa a custar 15,00\s€ em todas as salas/)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar o novo preço' }))
    await waitFor(() => expect(adminApi.updatePricing).toHaveBeenCalledWith('15.00', api))
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument())
  })

  it('an organisation with no price and no room is asked to set one', async () => {
    vi.mocked(adminApi.getPricing).mockResolvedValue({ hourly_rate: null, currency: 'EUR', room_rates: [] })
    renderCard()
    expect(await screen.findByRole('status')).toHaveTextContent('Ainda não há um preço avulso definido.')
  })

  it('a refusal from the API is shown and the price in force stays', async () => {
    vi.mocked(adminApi.updatePricing).mockRejectedValue(http(403, 'You do not have admin access to this organization'))
    const user = userEvent.setup()
    renderCard()
    await waitFor(() => expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('11,00'))
    await typePrice(user, '13')
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Confirmar o novo preço' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('You do not have admin access to this organization')
    expect(screen.queryByText('Preço avulso guardado.')).not.toBeInTheDocument()
  })

  it('a failed load says so and can be retried', async () => {
    vi.mocked(adminApi.getPricing).mockRejectedValueOnce(http(500, 'boom')).mockResolvedValue(priced)
    const user = userEvent.setup()
    renderCard()
    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar o preço avulso.')
    await user.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    await waitFor(() => expect(screen.getByLabelText('Preço por hora (€)')).toHaveValue('11,00'))
  })

  it('sits on the packs page, above the packs', async () => {
    renderCard(<AdminPackagesPage />)
    const card = await screen.findByTestId('payg-price-card')
    expect(within(card).getByRole('heading', { level: 2, name: 'Preço avulso' })).toBeInTheDocument()
    await waitFor(() => expect(within(card).getByLabelText('Preço por hora (€)')).toHaveValue('11,00'))
    const table = screen.getByRole('table')
    expect(card.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})
