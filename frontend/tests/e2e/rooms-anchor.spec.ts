import { mkdirSync } from 'node:fs'
import type { Page } from '@playwright/test'
import { test, expect, API_URL } from './fixtures'

/**
 * U07: "Salas / Rooms" in the menu lands on the rooms, not on the venue's
 * map. With one space, `/spaces` opens with the venue header and "Onde
 * estamos" above the rooms; the link is `/spaces#salas` and the page ends
 * with the "Salas Disponíveis" heading just below the sticky bar — clicked
 * from another page (rooms already cached, or not), loaded directly with the
 * hash, and on a phone — and it is still there once everything that loads
 * late (the map frame, the room photos) has loaded.
 *
 * Read-only on the seeded space. UI_EVIDENCE_DIR, when set, receives a
 * screenshot of each landing (docs/ui-evidence/U07/).
 */

// The heading sits 80px from the top (`scroll-mt-20`) under a 65px bar: 15px
// of air. Anything between "touching the bar" and "a line of text lower" is
// the same landing; the defect this guards against is hundreds of pixels.
const MAX_GAP = 32

const heading = (page: Page) => page.getByRole('heading', { name: 'Salas Disponíveis' })

/** Pixels between the sticky bar's bottom edge and the heading's top edge. */
const gapBelowBar = (page: Page) =>
  page.evaluate(() => {
    const bar = document.querySelector('nav')!.getBoundingClientRect()
    const target = document.getElementById('salas')!.getBoundingClientRect()
    return Math.round(target.top - bar.bottom)
  })

/** Everything that arrives after the first paint has arrived. */
async function everythingLoaded(page: Page) {
  await expect(heading(page)).toBeVisible({ timeout: 15000 })
  await page.waitForLoadState('load')
  // The map is inserted only after the page's load event (P1.3).
  await expect(page.getByTestId('map-frame').locator('iframe')).toBeAttached({ timeout: 15000 })
  // The photos of the cards on screen.
  await page.waitForFunction(() => {
    const onScreen = Array.from(document.querySelectorAll<HTMLImageElement>('[data-testid="room-card"] img')).filter((img) => {
      const box = img.getBoundingClientRect()
      return box.bottom > 0 && box.top < window.innerHeight
    })
    return onScreen.every((img) => img.complete)
  })
}

async function expectLandedOnRooms(page: Page, shot: string) {
  await everythingLoaded(page)
  if (process.env.UI_EVIDENCE_DIR) {
    mkdirSync(process.env.UI_EVIDENCE_DIR, { recursive: true })
    await page.screenshot({ path: `${process.env.UI_EVIDENCE_DIR}/${shot}.jpg`, type: 'jpeg', quality: 80 })
  }
  await expect.poll(() => gapBelowBar(page), { message: 'the rooms heading sits just below the sticky bar' }).toBeLessThanOrEqual(MAX_GAP)
  expect(await gapBelowBar(page)).toBeGreaterThanOrEqual(0)
  await expect(heading(page)).toBeInViewport()
  // And it stays: nothing that settles afterwards moves it.
  await page.waitForTimeout(700)
  const settled = await gapBelowBar(page)
  expect(settled).toBeGreaterThanOrEqual(0)
  expect(settled).toBeLessThanOrEqual(MAX_GAP)
}

test.describe('"Salas" lands on the rooms heading', () => {
  test.beforeEach(async ({ request }) => {
    const { spaces } = await (await request.get(`${API_URL}/spaces`)).json()
    test.skip(spaces.length !== 1, `single-space mode needs exactly one public space; this stack has ${spaces.length}`)
  })

  test('clicked in the menu on the landing page', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('navigation').getByRole('link', { name: 'Salas', exact: true }).click()
    await expect(page).toHaveURL(/\/spaces#salas$/)
    await expectLandedOnRooms(page, 'desktop-from-landing')
  })

  test('clicked in the footer, from the bottom of the landing page', async ({ page }) => {
    await page.goto('/')
    const link = page.getByRole('contentinfo').getByRole('link', { name: 'Salas', exact: true })
    await link.scrollIntoViewIfNeeded()
    await link.click()
    await expect(page).toHaveURL(/\/spaces#salas$/)
    await expectLandedOnRooms(page, 'desktop-from-footer')
  })

  test('clicked on a page that has not loaded the rooms yet', async ({ page }) => {
    // The 404 page carries the menu and nothing of the space's rooms: the
    // rooms page starts on its skeleton, and the heading arrives afterwards.
    await page.goto('/esta-pagina-nao-existe')
    await page.getByRole('navigation').getByRole('link', { name: 'Salas', exact: true }).click()
    await expect(page).toHaveURL(/\/spaces#salas$/)
    await expectLandedOnRooms(page, 'desktop-from-404')
  })

  test('loaded directly with the hash', async ({ page }) => {
    await page.goto('/spaces#salas')
    await expectLandedOnRooms(page, 'desktop-direct')
  })

  test('and then lets go: the customer scrolls back to the top and stays there', async ({ page }) => {
    await page.goto('/spaces#salas')
    await everythingLoaded(page)
    await expect.poll(() => gapBelowBar(page)).toBeLessThanOrEqual(MAX_GAP)
    await page.mouse.move(400, 400)
    await page.mouse.wheel(0, -5000)
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
    await page.waitForTimeout(700)
    expect(await page.evaluate(() => window.scrollY)).toBe(0)
  })

  test('without the hash the page still opens at the top', async ({ page }) => {
    await page.goto('/spaces')
    await everythingLoaded(page)
    expect(await page.evaluate(() => window.scrollY)).toBe(0)
  })

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

    test('tapped in the menu sheet', async ({ page }) => {
      await page.goto('/')
      await page.getByRole('button', { name: 'Abrir menu' }).tap()
      await page.getByTestId('mobile-menu').getByRole('link', { name: 'Salas', exact: true }).tap()
      await expect(page).toHaveURL(/\/spaces#salas$/)
      await expect(page.getByTestId('mobile-menu')).toHaveCount(0)
      await expectLandedOnRooms(page, 'mobile-from-menu')
    })

    test('loaded directly with the hash', async ({ page }) => {
      await page.goto('/spaces#salas')
      await expectLandedOnRooms(page, 'mobile-direct')
    })
  })
})
