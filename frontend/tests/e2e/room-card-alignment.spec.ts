import type { Page } from '@playwright/test'
import { test, expect, API_URL, createRoom, removeRoom, type Room } from './fixtures'

/**
 * U03: the booking action sits on the bottom edge of every room card, so in a
 * row the buttons line up whatever each card holds — no tags or several, a
 * name on one line or on two. Measured in the browser, at the three layouts
 * the grid has (one, two and three columns).
 */

const WIDTHS = [
  { name: 'desktop', width: 1440, height: 900, columns: 3 },
  { name: 'tablet', width: 820, height: 1180, columns: 2 },
  { name: 'mobile', width: 390, height: 844, columns: 1 },
] as const

type CardBox = { name: string; top: number; bottom: number; actionBottom: number }

async function measure(page: Page): Promise<CardBox[]> {
  return page.getByTestId('room-card').evaluateAll((cards) =>
    cards.map((card) => {
      // The carousel has buttons of its own; the action is the one that books.
      const action = Array.from(card.querySelectorAll('a, button')).find((el) => /Reservar Esta Sala/i.test(el.textContent ?? ''))
      if (!action) throw new Error('a room card without its booking action')
      const box = card.getBoundingClientRect()
      return {
        name: card.querySelector('h3')?.textContent?.trim() ?? '',
        top: box.top,
        bottom: box.bottom,
        actionBottom: action.getBoundingClientRect().bottom,
      }
    }),
  )
}

/** Cards that share a top edge are one row of the grid. */
function rows(cards: CardBox[]): CardBox[][] {
  const byTop = new Map<number, CardBox[]>()
  for (const card of cards) {
    const key = Math.round(card.top)
    byTop.set(key, [...(byTop.get(key) ?? []), card])
  }
  return Array.from(byTop.values())
}

function expectAligned(cards: CardBox[], where: string) {
  const insets = cards.map((c) => c.bottom - c.actionBottom)
  for (const row of rows(cards)) {
    const names = row.map((c) => c.name).join(' | ')
    for (const card of row) {
      expect(Math.abs(card.bottom - row[0].bottom), `${where}: equal-height cards in the row [${names}]`).toBeLessThanOrEqual(1)
      expect(Math.abs(card.actionBottom - row[0].actionBottom), `${where}: buttons on one line in the row [${names}]`).toBeLessThanOrEqual(1)
    }
  }
  // Pinned, not merely level: the same distance from the card's bottom edge
  // on every card — the only thing a one-column layout can be held to.
  for (const inset of insets) {
    expect(inset, `${where}: the action is inside the card`).toBeGreaterThan(0)
    expect(Math.abs(inset - insets[0]), `${where}: the action sits on the bottom edge of every card`).toBeLessThanOrEqual(1)
  }
}

async function atWidth(page: Page, vp: (typeof WIDTHS)[number]) {
  await page.setViewportSize({ width: vp.width, height: vp.height })
  // One frame for the grid to reflow at the new width.
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
}

test.describe('room cards: the action is pinned to the bottom (U03)', () => {
  test.beforeEach(async ({ request }) => {
    const { spaces } = await (await request.get(`${API_URL}/spaces`)).json()
    test.skip(spaces.length !== 1, `the rooms view at /spaces needs exactly one public space; this stack has ${spaces.length}`)
  })

  test('rooms page: rooms with no, one and several tags, and a name on two lines', async ({ page, api, admin }) => {
    const rooms: Room[] = []
    try {
      rooms.push(await createRoom(api, admin, { name: `Alinhamento ${Date.now()} consultas individuais e de casal`, amenities: ['Wi-Fi', 'Poltronas confortáveis', 'Secretária'] }))
      rooms.push(await createRoom(api, admin, { amenities: [] }))
      rooms.push(await createRoom(api, admin, { amenities: ['Wi-Fi'] }))
      rooms.push(await createRoom(api, admin, { amenities: ['Wi-Fi', 'Poltronas confortáveis', 'Secretária', 'Luz natural', 'Sala de espera'] }))

      // The page lists every active room in an order that is not stable, and
      // other specs add rooms of their own while this runs. Keep this test's
      // four, in this order, so each row mixes tag counts by construction.
      const ids = rooms.map((r) => r.id)
      await page.route(/\/api\/v1\/spaces\/[0-9a-f-]{36}$/, async (route) => {
        const response = await route.fetch()
        const body = (await response.json()) as { rooms: Room[] }
        const mine = ids.map((id) => body.rooms.find((r) => r.id === id)).filter((r): r is Room => !!r)
        await route.fulfill({ response, json: { ...body, rooms: mine } })
      })

      await page.setViewportSize({ width: WIDTHS[0].width, height: WIDTHS[0].height })
      await page.goto('/spaces')
      await expect(page.getByTestId('room-card')).toHaveCount(rooms.length, { timeout: 15000 })
      await page.evaluate(() => document.fonts.ready)

      for (const vp of WIDTHS) {
        await atWidth(page, vp)
        const cards = await measure(page)
        expect(rows(cards)[0], `${vp.name}: ${vp.columns} card(s) in the first row`).toHaveLength(vp.columns)
        expectAligned(cards, `/spaces @ ${vp.name}`)
      }
    } finally {
      for (const room of rooms) await removeRoom(api, admin, room.id)
    }
  })

  test('landing: a card that grows does not leave its neighbours\' buttons behind', async ({ page }) => {
    await page.setViewportSize({ width: WIDTHS[0].width, height: WIDTHS[0].height })
    await page.goto('/')
    const cards = page.getByTestId('room-card')
    await expect(cards.first()).toBeVisible({ timeout: 15000 })
    await page.evaluate(() => document.fonts.ready)
    // The landing is rendered on the server from the seeded rooms, which all
    // carry the same tags. Stand in for a name that wraps onto several lines
    // by making the first card's heading taller: its neighbours in the row
    // must keep their actions level with it.
    await cards.first().getByRole('heading').first().evaluate((heading) => {
      ;(heading as HTMLElement).style.minHeight = '7rem'
    })

    for (const vp of WIDTHS) {
      await atWidth(page, vp)
      const measured = await measure(page)
      expect(rows(measured)[0], `${vp.name}: ${vp.columns} card(s) in the first row`).toHaveLength(vp.columns)
      expectAligned(measured, `landing @ ${vp.name}`)
    }
  })
})
