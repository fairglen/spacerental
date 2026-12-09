import { randomUUID } from 'node:crypto'
import { test, expect, API_ORIGIN, API_URL } from './fixtures'
import { ADMIN_STORAGE_STATE } from './global-setup'

const BASE_URL = process.env.E2E_BASE_URL || 'http://localhost:3000'
const EN_COOKIE = { name: 'flowspace.locale', value: 'en', url: BASE_URL }

type StubEmail = { to: string; subject: string; reply_to: string | null; links: string[] }

async function mailbox(request: import('@playwright/test').APIRequestContext): Promise<StubEmail[]> {
  const response = await request.get(`${API_ORIGIN}/__test__/emails`)
  expect(response.ok(), await response.text()).toBeTruthy()
  return ((await response.json()) as { emails: StubEmail[] }).emails
}

/**
 * U08 — "Agendar visita": someone who wants to see the space before booking
 * finds the page from the landing, sends the form and gets a reference; the
 * inbox and the visitor each get their email. Every address is unique per
 * run, so no other spec's rows or mailbox entries can match (Q41).
 */
test('a visitor books a visit from the hero and both emails go out', async ({ page, request }) => {
  const visitorEmail = `visita-${randomUUID().slice(0, 8)}@example.com`
  const visitorName = `Ana Visita ${randomUUID().slice(0, 6)}`

  await page.goto('/')
  // Three ways in — the hero, "Como Funciona" and the footer — and none in the top bar.
  await expect(page.getByTestId('how-it-works-visit').getByRole('link', { name: 'Agendar visita' })).toHaveAttribute('href', '/agendar-visita')
  await expect(page.locator('footer').getByRole('link', { name: 'Agendar visita' })).toHaveAttribute('href', '/agendar-visita')
  await expect(page.getByRole('navigation').getByRole('link', { name: 'Agendar visita' })).toHaveCount(0)

  await page.locator('main section').first().getByRole('link', { name: 'Agendar visita' }).click()
  await expect(page).toHaveURL(/\/agendar-visita$/)
  await expect(page.getByRole('heading', { level: 1, name: 'Agendar visita' })).toBeVisible()
  await expect(page.getByText('As visitas são feitas por marcação')).toBeVisible()
  await expect(page.getByTestId('visit-contract-note')).toContainText('A primeira reserva requer um contrato')

  // Nothing leaves an empty form.
  await page.getByRole('button', { name: 'Pedir visita' }).click()
  await expect(page.getByText('Indique o seu nome.')).toBeVisible()
  await expect(page.getByText('Para enviar o pedido, é necessário dar esta autorização.')).toBeVisible()

  await page.getByLabel('Nome').fill(visitorName)
  await page.getByLabel('Email').fill(visitorEmail)
  await page.getByLabel('Telefone').fill('+351 912 345 678')
  await page.getByLabel('Profissão ou área de atuação').fill('Psicologia clínica')
  await page.getByText('Terça', { exact: true }).click()
  await page.getByText('Quinta', { exact: true }).click()
  await page.getByText('Manhã (08:00–12:00)', { exact: true }).click()
  await expect(page.getByRole('checkbox', { name: 'Terça' })).toBeChecked()
  await page.getByLabel(/^Mensagem/).fill('E2E: gostava de ver a sala maior.')
  await page.getByRole('checkbox', { name: /Autorizo o FlowSpace/ }).check()
  await page.getByRole('button', { name: 'Pedir visita' }).click()

  const success = page.getByTestId('visit-success')
  await expect(success).toBeVisible({ timeout: 10000 })
  await expect(success).toBeInViewport()
  await expect(success).toContainText('Pedido enviado')
  await expect(success).toContainText(/#[0-9A-F]{8}/)
  await expect(success).toContainText(`Enviámos uma confirmação para ${visitorEmail}`)
  const reference = (await success.textContent())!.match(/#([0-9A-F]{8})/)![1]

  const emails = await mailbox(request)
  const inbox = emails.find((m) => m.subject === `[Visita] ${visitorName} — #${reference}`)
  expect(inbox, 'the inbox copy reached the stub mailbox').toBeTruthy()
  expect(inbox!.to).toBe('geral+support@flowspace.pt')
  expect(inbox!.reply_to).toBe(visitorEmail)
  expect(inbox!.links.some((l) => l.includes('/admin/support/'))).toBe(true)
  const confirmation = emails.find((m) => m.subject === `[FlowSpace] Recebemos o seu pedido de visita #${reference}`)
  expect(confirmation, 'the visitor confirmation reached the stub mailbox').toBeTruthy()
  expect(confirmation!.to).toBe(visitorEmail)
  expect(confirmation!.reply_to).toBe('geral+support@flowspace.pt')
})

test('in English the page is "Book a visit" on its own route and the confirmation is in English', async ({ browser, contextOptions, request }) => {
  const visitorEmail = `visit-${randomUUID().slice(0, 8)}@example.com`
  const context = await browser.newContext({ ...contextOptions, locale: 'en-GB' })
  await context.addCookies([EN_COOKIE])
  try {
    const page = await context.newPage()
    await page.goto('/')
    await page.locator('main section').first().getByRole('link', { name: 'Book a visit' }).click()
    await expect(page).toHaveURL(/\/book-a-visit$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Book a visit' })).toBeVisible()
    await expect(page.getByTestId('visit-contract-note')).toContainText('Your first reservation requires a contract')

    await page.getByLabel('Name').fill('Ana Visitor')
    await page.getByLabel('Email').fill(visitorEmail)
    await page.getByLabel('Phone').fill('+351 912 345 678')
    await page.getByLabel('Profession or area of practice').fill('Clinical psychology')
    await page.getByText('Saturday', { exact: true }).click()
    await page.getByRole('checkbox', { name: /I agree that FlowSpace/ }).check()
    await page.getByRole('button', { name: 'Request a visit' }).click()

    const success = page.getByTestId('visit-success')
    await expect(success).toContainText('Request sent', { timeout: 10000 })
    const reference = (await success.textContent())!.match(/#([0-9A-F]{8})/)![1]
    const emails = await mailbox(request)
    const confirmation = emails.find((m) => m.subject === `[FlowSpace] We received your visit request #${reference}`)
    expect(confirmation, 'the English confirmation reached the stub mailbox').toBeTruthy()
    expect(confirmation!.to).toBe(visitorEmail)
  } finally {
    await context.close()
  }
})

test('/book-a-visit opens in English for someone who never chose a language, and the site follows', async ({ browser, contextOptions }) => {
  // No locale cookie: a first visit through a link to the English route.
  const context = await browser.newContext({ ...contextOptions })
  try {
    const page = await context.newPage()
    await page.goto('/book-a-visit')
    await expect(page.getByRole('heading', { level: 1, name: 'Book a visit' })).toBeVisible()
    // The choice is made theirs: the bar follows, and so does the next page.
    await expect(page.locator('footer').getByRole('link', { name: 'Book a visit' })).toBeVisible()
    await page.goto('/agendar-visita')
    await expect(page.getByRole('heading', { level: 1, name: 'Book a visit' })).toBeVisible()
  } finally {
    await context.close()
  }
})

test.describe('the operator', () => {
  test.use({ storageState: ADMIN_STORAGE_STATE })

  test('finds the visit request in the inbox, named as a visit, with its answers', async ({ page, api }) => {
    const visitorEmail = `visita-${randomUUID().slice(0, 8)}@example.com`
    const sent = await api.post(`${API_URL}/support/visit-requests`, {
      data: {
        name: 'Ana Inbox', email: visitorEmail, phone: '912 345 678', profession: 'Nutricionista',
        preferred_days: ['monday', 'friday'], preferred_times: ['evening'], message: 'E2E (inbox): posso ir ao fim do dia.',
        consent: true, locale: 'pt', context: {}, website: '',
      },
    })
    expect(sent.status(), await sent.text()).toBe(201)

    await page.goto('/admin/support')
    await expect(page.getByRole('heading', { name: 'Pedidos de ajuda' })).toBeVisible({ timeout: 15000 })
    const row = page.getByRole('row').filter({ hasText: visitorEmail }).first()
    await expect(row).toBeVisible({ timeout: 15000 })
    await expect(row).toContainText('Visita')
    await expect(row).toContainText('Pedido de visita')

    await row.getByRole('link', { name: /Abrir pedido/ }).click()
    const visit = page.getByRole('region', { name: 'Visita' })
    await expect(visit).toBeVisible({ timeout: 15000 })
    await expect(visit).toContainText('Ana Inbox')
    await expect(visit).toContainText('912 345 678')
    await expect(visit).toContainText('Nutricionista')
    await expect(visit).toContainText('segunda-feira, sexta-feira')
    await expect(visit).toContainText('Noite (18:00–22:00)')
    await expect(page.getByText('E2E (inbox): posso ir ao fim do dia.')).toBeVisible()
  })
})
