import { test, expect, packageByHours } from './fixtures'

/**
 * U06: on the landing each pack says what one of its hours costs, next to the
 * pay-as-you-go hour when the pack is the cheaper of the two — written the
 * way the visitor's language writes money, by the server and by the browser
 * alike (the block is server-rendered and then hydrated).
 *
 * The numbers are read back from the page rather than pinned: other specs add
 * rooms and packs of their own while this runs. What is held is the shape of
 * the line, that the pack's hour is its price ÷ its hours, and that a
 * comparison only appears when the pack is the cheaper one.
 */
const SHAPES = {
  pt: {
    cookie: 'pt',
    buy: /Comprar Pack/i,
    line: /^(\d+,\d{2})\s€\/hora(?: · avulso: (?:desde )?(\d+,\d{2})\s€\/hora)?$/,
    old: /Poupe|face ao preço/i,
    number: (text: string) => Number(text.replace(',', '.')),
  },
  en: {
    cookie: 'en',
    buy: /Buy Pack/i,
    line: /^€(\d+\.\d{2})\/hour(?: · pay-as-you-go: (?:from )?€(\d+\.\d{2})\/hour)?$/,
    old: /Save .* versus/i,
    number: (text: string) => Number(text),
  },
} as const

for (const locale of ['pt', 'en'] as const) {
  test(`landing pricing (${locale}): every pack shows its price per hour, compared with the pay-as-you-go hour only when cheaper`, async ({ page, context, api, admin, baseURL }) => {
    const shape = SHAPES[locale]
    const seeded = await packageByHours(api, admin.orgId, 10)
    await context.addCookies([{ name: 'flowspace.locale', value: shape.cookie, url: baseURL ?? 'http://localhost:3000' }])
    const problems: string[] = []
    page.on('console', (message) => {
      if (message.type() === 'error' && /hydrat|did not match|Minified React error #(418|423|425)/i.test(message.text())) problems.push(message.text())
    })

    await page.goto('/')
    const pricing = page.locator('#precos')
    const packCards = pricing.locator('.rounded-xl').filter({ has: page.getByRole('link', { name: shape.buy }).or(page.getByRole('button', { name: shape.buy })) })
    await expect(packCards.first()).toBeVisible({ timeout: 15000 })
    await expect(pricing).not.toContainText(shape.old)

    const count = await packCards.count()
    for (let i = 0; i < count; i++) {
      const items = (await packCards.nth(i).getByRole('listitem').allInnerTexts()).map((text) => text.replace(/\s+/g, ' ').trim())
      const lines = items.map((text) => shape.line.exec(text)).filter((match): match is RegExpExecArray => match !== null)
      expect(lines, `one price-per-hour line among ${JSON.stringify(items)}`).toHaveLength(1)
      const [, own, payg] = lines[0]
      if (payg !== undefined) expect(shape.number(own), 'a comparison only for a cheaper pack').toBeLessThan(shape.number(payg))
    }

    // The seeded 10-hour pack: its hour is its price ÷ 10, to the cent.
    const seededCard = packCards.filter({ has: page.getByRole('heading', { name: seeded.name, exact: true }) }).first()
    const expected = new Intl.NumberFormat(locale === 'en' ? 'en-IE' : 'pt-PT', { style: 'currency', currency: 'EUR' }).format(Number(seeded.price) / seeded.hours)
    await expect(seededCard).toContainText(`${expected}/${locale === 'en' ? 'hour' : 'hora'}`)

    await page.waitForLoadState('networkidle')
    expect(problems, 'the server and the browser wrote the same amounts').toEqual([])
  })
}
