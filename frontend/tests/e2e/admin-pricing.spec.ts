import { randomUUID } from 'node:crypto'
import { API_URL, auth, contextAs, expect, seededRoom, test } from './fixtures'
import { ADMIN_STORAGE_STATE } from './global-setup'

/**
 * U05 as an operator: the avulso price on Admin → Pacotes.
 *
 * The price belongs to the whole organisation and every other spec books in
 * the seeded one at its seeded price, so nothing here changes it: the seeded
 * organisation is only read (and a change is taken as far as the confirm
 * step, then cancelled). The price is really set and changed by an operator
 * of an organisation of this spec's own — operator sign-up creates one, with
 * no space, so nothing public appears either.
 */
test.use({ viewport: { width: 1400, height: 1000 } })

test.describe('the seeded organisation', () => {
  test.use({ storageState: ADMIN_STORAGE_STATE })

  test('pricing: the price sits above the packs, is validated, asks before changing, and the rooms point to it', async ({ page, api, admin }) => {
    const before = await (await api.get(`${API_URL}/admin/pricing`, { headers: auth(admin.token), params: { org_id: admin.orgId } })).json()
    expect(before.pricing.hourly_rate, 'the demo seed gives the organisation one price').not.toBeNull()
    const shown = Number(before.pricing.hourly_rate).toFixed(2).replace('.', ',')

    await page.goto('/admin/packages')
    const card = page.getByTestId('payg-price-card')
    await expect(card.getByRole('heading', { name: 'Preço avulso' })).toBeVisible()
    const field = card.getByLabel('Preço por hora (€)')
    await expect(field).toHaveValue(shown)
    // Nothing to save until it changes.
    await expect(card.getByRole('button', { name: 'Guardar preço' })).toBeDisabled()
    // The packs are still there, below it.
    await expect(page.getByRole('table', { name: 'Packs' })).toBeVisible()

    // Three decimals are refused before anything is sent.
    await field.fill('12,345')
    await card.getByRole('button', { name: 'Guardar preço' }).click()
    await expect(card.getByRole('alert')).toHaveText('No máximo duas casas decimais (cêntimos).')
    await expect(page.getByRole('dialog')).toHaveCount(0)

    // A valid amount is confirmed first; cancelling leaves the price alone.
    await field.fill('99,90')
    await card.getByRole('button', { name: 'Guardar preço' }).click()
    const dialog = page.getByRole('dialog', { name: 'Alterar o preço avulso' })
    await expect(dialog).toContainText(new RegExp(`passa de ${shown}\\s€ para 99,90\\s€ em todas as salas`))
    await dialog.getByRole('button', { name: 'Cancelar' }).click()
    await expect(dialog).toBeHidden()
    const after = await (await api.get(`${API_URL}/admin/pricing`, { headers: auth(admin.token), params: { org_id: admin.orgId } })).json()
    expect(after).toEqual(before)

    // A room has no price of its own to edit any more: it shows the
    // organisation's, read-only, and says where it changes.
    const room = await seededRoom(api, admin.spaceId, 'Sala Calma')
    await page.goto(`/admin/rooms/${room.id}`)
    const roomPrice = page.getByLabel('€/hora')
    await expect(roomPrice).toHaveValue(String(Number(before.pricing.hourly_rate)))
    await expect(roomPrice).toHaveAttribute('readonly', '')
    await page.getByText('É o preço avulso, igual em todas as salas.').getByRole('link', { name: 'Pacotes' }).click()
    await expect(page).toHaveURL(/\/admin\/packages$/)
  })
})

test('pricing: an operator sets the first price of their organisation, then changes it, and it survives a reload', async ({ browser, contextOptions, api }) => {
  const email = `preco-${randomUUID().slice(0, 12)}@example.com`
  const password = 'Operador-Teste-2026!'
  const registered = await api.post(`${API_URL}/auth/register/operator`, { data: { email, password, name: 'Operador Preço' } })
  expect(registered.ok(), await registered.text()).toBeTruthy()
  const token = (await registered.json()).access_token as string
  const memberships = await (await api.get(`${API_URL}/auth/memberships`, { headers: auth(token) })).json()
  const orgId = memberships.memberships[0].org_id as string
  const pricing = async () => (await (await api.get(`${API_URL}/admin/pricing`, { headers: auth(token), params: { org_id: orgId } })).json()).pricing

  expect(await pricing()).toEqual({ hourly_rate: null, currency: 'EUR', room_rates: [] })

  const context = await contextAs(browser, { email, password }, { ...contextOptions, viewport: { width: 1400, height: 1000 } })
  const page = await context.newPage()
  try {
    await page.goto('/admin/packages')
    const card = page.getByTestId('payg-price-card')
    await expect(card.getByRole('status')).toContainText('Ainda não há um preço avulso definido.')
    const field = card.getByLabel('Preço por hora (€)')
    await expect(field).toHaveValue('')

    await field.fill('12,5')
    await card.getByRole('button', { name: 'Guardar preço' }).click()
    let dialog = page.getByRole('dialog', { name: 'Alterar o preço avulso' })
    await expect(dialog).toContainText(/Uma hora avulsa passa a custar 12,50\s€ em todas as salas/)
    await dialog.getByRole('button', { name: 'Confirmar o novo preço' }).click()
    await expect(page.getByText('Preço avulso guardado.').first()).toBeVisible({ timeout: 10000 })
    await expect(field).toHaveValue('12,50')
    await expect(card.getByRole('status')).toHaveCount(0)
    expect((await pricing()).hourly_rate).toBe('12.50')

    // A reload reads it back; a second change says from what to what.
    await page.reload()
    await expect(field).toHaveValue('12,50')
    await field.fill('15')
    await card.getByRole('button', { name: 'Guardar preço' }).click()
    dialog = page.getByRole('dialog', { name: 'Alterar o preço avulso' })
    await expect(dialog).toContainText(/passa de 12,50\s€ para 15,00\s€ em todas as salas/)
    await dialog.getByRole('button', { name: 'Confirmar o novo preço' }).click()
    await expect(field).toHaveValue('15,00', { timeout: 10000 })
    expect((await pricing()).hourly_rate).toBe('15.00')

    // Both changes are in the organisation's history, oldest last.
    const audit = await (await api.get(`${API_URL}/admin/audit`, { headers: auth(token), params: { org_id: orgId, entity_type: 'organization' } })).json()
    const changes = audit.actions.filter((a: { action: string }) => a.action === 'pricing.update')
    expect(changes.map((a: { before: { payg_hourly_rate: string | null }; after: { payg_hourly_rate: string } }) => [a.before.payg_hourly_rate, a.after.payg_hourly_rate])).toEqual([['12.50', '15.00'], [null, '12.50']])
  } finally {
    await context.close()
  }
})
