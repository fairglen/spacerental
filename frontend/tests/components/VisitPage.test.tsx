import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { useSession } from 'next-auth/react'
import { VisitForm } from '@/components/visit/VisitForm'
import { VisitPage } from '@/components/visit/VisitPage'
import { VISIT_COPY, PRIVACY_URL } from '@/components/visit/copy'
import { generateMetadata as ptMetadata } from '@/app/agendar-visita/layout'
import { generateMetadata as enMetadata } from '@/app/book-a-visit/layout'
import { adoptedLocale } from '@/app/book-a-visit/visitLocale'
import { supportApi } from '@/lib/api'
import { LOCALE_COOKIE, getLocale, resetLocaleForTests, setLocale, t } from '@/lib/i18n'

vi.mock('next-auth/react', () => ({
  useSession: vi.fn(),
  signIn: vi.fn(),
  signOut: vi.fn(),
}))
// The page is the form between the site's bar and footer; those have their own tests.
vi.mock('@/components/layout/Navbar', () => ({ Navbar: () => <nav data-testid="navbar" /> }))
vi.mock('@/components/layout/Footer', () => ({ Footer: () => <footer data-testid="footer" /> }))

// The routes read the request's locale cookie on the server.
const requestCookies = vi.hoisted(() => ({ locale: undefined as string | undefined }))
vi.mock('next/headers', () => ({
  cookies: () => ({
    get: (name: string) => (name === LOCALE_COOKIE && requestCookies.locale ? { name, value: requestCookies.locale } : undefined),
  }),
}))

const pt = VISIT_COPY.pt
const en = VISIT_COPY.en
const RECEIPT = { id: '3f9a12bc-0000-4000-8000-000000000000', reference: '3F9A12BC', status: 'new' as const, created_at: '2026-12-08T10:00:00Z' }

function failure(status: number): AxiosError {
  return new AxiosError('failed', String(status), undefined, undefined, {
    status,
    statusText: 'failed',
    data: {},
    headers: {},
    config: { headers: new AxiosHeaders() },
  })
}

function signedOut() {
  vi.mocked(useSession).mockReturnValue({ data: null, status: 'unauthenticated', update: vi.fn() })
}

async function fillRequired(user: ReturnType<typeof userEvent.setup>, copy = pt) {
  await user.type(screen.getByLabelText(copy.fields.name), 'Ana Silva')
  await user.type(screen.getByLabelText(copy.fields.email), 'ana@example.com')
  await user.type(screen.getByLabelText(copy.fields.phone), '+351 912 345 678')
  await user.type(screen.getByLabelText(copy.fields.profession), 'Psicóloga clínica')
  await user.click(screen.getByRole('checkbox', { name: copy.fields.consent }))
}

beforeEach(() => {
  vi.restoreAllMocks()
  resetLocaleForTests()
  requestCookies.locale = undefined
  signedOut()
})

describe('VisitForm (U08)', () => {
  it('refuses an empty form field by field and sends nothing', async () => {
    const createVisit = vi.spyOn(supportApi, 'createVisit')
    const user = userEvent.setup()
    render(<VisitForm locale="pt" />)

    await user.click(screen.getByRole('button', { name: pt.submit }))

    expect(await screen.findByText(pt.errors.name)).toBeInTheDocument()
    expect(screen.getByText(pt.errors.email)).toBeInTheDocument()
    expect(screen.getByText(pt.errors.phone)).toBeInTheDocument()
    expect(screen.getByText(pt.errors.profession)).toBeInTheDocument()
    expect(screen.getByText(pt.errors.consent)).toBeInTheDocument()
    expect(screen.getByLabelText(pt.fields.name)).toHaveAttribute('aria-invalid', 'true')
    expect(createVisit).not.toHaveBeenCalled()
  })

  it.each(['12345', 'liga-me', '+351 912 345 678 912 345 678'])('refuses the phone "%s"', async (phone) => {
    const createVisit = vi.spyOn(supportApi, 'createVisit')
    const user = userEvent.setup()
    render(<VisitForm locale="pt" />)
    await fillRequired(user)
    await user.clear(screen.getByLabelText(pt.fields.phone))
    await user.type(screen.getByLabelText(pt.fields.phone), phone)
    await user.click(screen.getByRole('button', { name: pt.submit }))
    expect(await screen.findByText(pt.errors.phone)).toBeInTheDocument()
    expect(createVisit).not.toHaveBeenCalled()
  })

  it('sends every answer with the page language and shows the reference', async () => {
    const createVisit = vi.spyOn(supportApi, 'createVisit').mockResolvedValue(RECEIPT)
    const user = userEvent.setup()
    render(<VisitForm locale="pt" />)

    await fillRequired(user)
    await user.click(screen.getByRole('checkbox', { name: pt.days.tuesday }))
    await user.click(screen.getByRole('checkbox', { name: pt.days.thursday }))
    await user.click(screen.getByRole('checkbox', { name: pt.times.morning }))
    await user.type(screen.getByLabelText(new RegExp(`^${pt.fields.message}`)), '  Gostava de ver a sala maior.  ')
    await user.click(screen.getByRole('button', { name: pt.submit }))

    const success = await screen.findByTestId('visit-success')
    expect(success).toHaveAttribute('role', 'status')
    expect(within(success).getByRole('heading', { name: pt.success.title })).toHaveFocus()
    expect(success).toHaveTextContent('#3F9A12BC')
    expect(success).toHaveTextContent('ana@example.com')
    expect(within(success).getByRole('link', { name: pt.success.rooms })).toHaveAttribute('href', '/spaces')
    // The form is gone: one request per page load unless the visitor comes back.
    expect(screen.queryByRole('button', { name: pt.submit })).not.toBeInTheDocument()

    expect(createVisit).toHaveBeenCalledTimes(1)
    const [body, api] = createVisit.mock.calls[0]
    expect(body).toMatchObject({
      name: 'Ana Silva',
      email: 'ana@example.com',
      phone: '+351 912 345 678',
      profession: 'Psicóloga clínica',
      preferred_days: ['tuesday', 'thursday'],
      preferred_times: ['morning'],
      message: 'Gostava de ver a sala maior.',
      consent: true,
      locale: 'pt',
      website: '',
    })
    expect(body.context).toEqual(expect.objectContaining({ page_url: expect.any(String), viewport: expect.any(String), timestamp: expect.any(String) }))
    // Signed out: the plain client, not an authenticated one.
    expect(api).toBeUndefined()
  })

  it('is the same form in English, and says so to the API', async () => {
    const createVisit = vi.spyOn(supportApi, 'createVisit').mockResolvedValue(RECEIPT)
    const user = userEvent.setup()
    render(<VisitForm locale="en" />)

    await user.click(screen.getByRole('button', { name: en.submit }))
    expect(await screen.findByText(en.errors.name)).toBeInTheDocument()

    await fillRequired(user, en)
    await user.click(screen.getByRole('button', { name: en.submit }))
    expect(await screen.findByTestId('visit-success')).toHaveTextContent(en.success.title)
    expect(createVisit.mock.calls[0][0]).toMatchObject({ locale: 'en', preferred_days: [], preferred_times: [] })
  })

  it('links the consent to the privacy policy and keeps the honeypot away from people', () => {
    render(<VisitForm locale="pt" />)
    const policy = screen.getByRole('link', { name: pt.fields.privacyLink })
    expect(policy).toHaveAttribute('href', PRIVACY_URL)
    expect(policy).toHaveAttribute('target', '_blank')
    expect(policy).toHaveAttribute('rel', 'noopener noreferrer')
    const honeypot = document.getElementById('visit-website') as HTMLInputElement
    expect(honeypot.closest('[aria-hidden="true"]')).not.toBeNull()
    expect(honeypot).toHaveAttribute('tabindex', '-1')
  })

  it.each([
    [429, () => t('errors.too_many_requests')],
    [422, () => pt.errors.invalid],
    [401, () => pt.errors.session],
    [500, () => pt.errors.generic],
  ])('explains a %i and keeps what was typed', async (status, message) => {
    vi.spyOn(supportApi, 'createVisit').mockRejectedValue(failure(status))
    const user = userEvent.setup()
    render(<VisitForm locale="pt" />)
    await fillRequired(user)
    await user.click(screen.getByRole('button', { name: pt.submit }))

    expect(await screen.findByText(message())).toHaveAttribute('role', 'alert')
    expect(screen.queryByTestId('visit-success')).not.toBeInTheDocument()
    expect(screen.getByLabelText(pt.fields.name)).toHaveValue('Ana Silva')
  })

  it('answers a signed-in customer at their account address', async () => {
    vi.mocked(useSession).mockReturnValue({
      data: { user: { email: 'cliente@example.com', name: 'Cliente' }, accessToken: 'token', expires: '2099-01-01' } as never,
      status: 'authenticated',
      update: vi.fn(),
    })
    const createVisit = vi.spyOn(supportApi, 'createVisit').mockResolvedValue(RECEIPT)
    const user = userEvent.setup()
    render(<VisitForm locale="pt" />)

    const email = screen.getByLabelText(pt.fields.email)
    await waitFor(() => expect(email).toHaveValue('cliente@example.com'))
    expect(email).toHaveAttribute('readonly')
    await user.type(screen.getByLabelText(pt.fields.name), 'Cliente')
    await user.type(screen.getByLabelText(pt.fields.phone), '912345678')
    await user.type(screen.getByLabelText(pt.fields.profession), 'Nutricionista')
    await user.click(screen.getByRole('checkbox', { name: pt.fields.consent }))
    await user.click(screen.getByRole('button', { name: pt.submit }))

    expect(await screen.findByTestId('visit-success')).toHaveTextContent('cliente@example.com')
    // The authenticated client carries the identity the API uses.
    expect(createVisit.mock.calls[0][1]).toBeDefined()
  })
})

describe('VisitPage (U08)', () => {
  it('says visits are by appointment and that the first reservation needs a contract, above the form', () => {
    render(<VisitPage />)
    expect(screen.getByRole('heading', { level: 1, name: pt.title })).toBeInTheDocument()
    expect(screen.getByText(pt.lead)).toBeInTheDocument()
    const note = screen.getByTestId('visit-contract-note')
    expect(note).toHaveTextContent(pt.contractNote)
    const form = screen.getByRole('button', { name: pt.submit }).closest('form')!
    expect(note.compareDocumentPosition(form) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('follows the language switcher', () => {
    setLocale('en')
    render(<VisitPage />)
    expect(screen.getByRole('heading', { level: 1, name: en.title })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: en.submit })).toBeInTheDocument()
  })

  it('the English route speaks English to a visitor who has not chosen a language, and makes it their choice', async () => {
    expect(getLocale()).toBe('pt')
    render(<VisitPage adoptLocale="en" />)
    // English from the first render, before the store has switched.
    expect(screen.getByRole('heading', { level: 1, name: en.title })).toBeInTheDocument()
    await waitFor(() => expect(getLocale()).toBe('en'))
    expect(document.cookie).toContain(`${LOCALE_COOKIE}=en`)
    // From then on the switcher is in charge again.
    setLocale('pt')
    expect(await screen.findByRole('heading', { level: 1, name: pt.title })).toBeInTheDocument()
  })
})

describe('the two routes (U08)', () => {
  it('title the tab in the language of the page', () => {
    expect(ptMetadata().title).toBe(pt.title)
    requestCookies.locale = 'en'
    expect(ptMetadata().title).toBe(en.title)
    expect(enMetadata().title).toBe(en.title)
  })

  it('/book-a-visit adopts English only when no language was chosen', () => {
    expect(adoptedLocale()).toBe('en')
    expect(enMetadata().title).toBe(en.title)
    requestCookies.locale = 'pt'
    expect(adoptedLocale()).toBeUndefined()
    expect(enMetadata().title).toBe(pt.title)
    requestCookies.locale = 'en'
    expect(adoptedLocale()).toBeUndefined()
  })
})
