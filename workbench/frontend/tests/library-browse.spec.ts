import { expect, test } from '@playwright/test'
import { screenshot } from './fixtures'
import { catalog, finance, support, templates } from './helpers/catalog'
import { expectFitsViewport } from './helpers/layout'
import { openLibrary } from './helpers/library-lab'
import { workspaceNav } from './helpers/navigation'

test('browse, filter and search the catalog with live counts', async ({
  page,
}, testInfo) => {
  await openLibrary(page)
  const results = page.getByRole('heading', { level: 2, name: /agents?$/ })
  const cards = page.locator('.library-card')
  const strip = page.locator('.library-filter-strip')
  await expect(results).toHaveText(`${templates.length} agents`)
  await expect(cards).toHaveCount(templates.length)
  await expect(strip.locator('.library-filter-menu > summary')).toHaveText([
    'Sector and industry',
    'Task',
    'Readiness',
    'Focus or preview',
    'Works with',
  ])
  const crossSectorCount = templates.filter(
    (item) => item.sector.id === 'cross-sector',
  ).length
  await strip.locator('.library-filter-menu > summary').first().click()
  const facet = (name: string) =>
    strip
      .locator('.library-facet')
      .filter({ has: page.getByText(name, { exact: true }) })
  await expect(facet('Works in any sector')).toContainText(
    String(crossSectorCount),
  )
  await facet('Works in any sector').click()
  await expect(facet('Works in any sector')).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await expect(results).toHaveText(`${crossSectorCount} agents`)
  await expect(cards).toHaveCount(crossSectorCount)
  for (const card of await cards.all()) {
    await expect(card).not.toContainText('Works in any sector')
    await expect(card).not.toContainText(/sample data/i)
  }
  await page.keyboard.press('Escape')
  await screenshot(page, testInfo, 'library-filtered.png')

  await page.getByRole('searchbox', { name: 'Search agents' }).fill('contract')
  await expect(cards).toHaveCount(1)
  await expect(cards.first()).toContainText(finance.label)
  await page
    .getByRole('searchbox', { name: 'Search agents' })
    .fill('fictional-nothing-matches-this')
  await expect(page.getByText('No agents match these filters.')).toBeVisible()
  await page
    .locator('.library-empty')
    .getByRole('button', { name: 'Clear filters' })
    .click()
  await expect(cards).toHaveCount(templates.length)
  await expectFitsViewport(page)
})

test('the library switches between cards and a list and remembers the choice', async ({
  page,
}) => {
  const state = await openLibrary(page, { ready: true })
  const view = page.getByRole('group', { name: 'View', exact: true })
  const cardsButton = view.getByRole('button', { name: 'Cards' })
  const listButton = view.getByRole('button', { name: 'List' })
  const cards = page.locator('.library-card')
  const table = page.getByRole('table', {
    name: 'Agents matching the current filters',
  })
  const rows = table.locator('tbody tr')
  const results = page.getByRole('heading', { level: 2, name: /agents?$/ })
  const stored = () =>
    page.evaluate(() => localStorage.getItem('foundry-lab-library-view'))

  await expect(cardsButton).toHaveAttribute('aria-pressed', 'true')
  await expect(listButton).toHaveAttribute('aria-pressed', 'false')
  await expect(cards).toHaveCount(templates.length)
  await expect(table).toHaveCount(0)

  await listButton.click()
  await expect(listButton).toHaveAttribute('aria-pressed', 'true')
  await expect(cardsButton).toHaveAttribute('aria-pressed', 'false')
  await expect(cards).toHaveCount(0)
  await expect(rows).toHaveCount(templates.length)
  await expect(results).toHaveText(`${templates.length} agents`)
  await expect(table.getByRole('columnheader')).toHaveText([
    'Agent',
    'Job',
    'Sector',
    'Readiness',
    'Action',
  ])
  expect(await stored()).toBe('list')
  // The one agent that is ready offers Chat; the rest open their page.
  const row = rows.filter({ hasText: support.label })
  await expect(row).toContainText(support.industry.label)
  await expect(row.getByRole('button', { name: 'Try in Chat' })).toBeVisible()
  await expect(
    table.getByRole('button', { name: 'Open', exact: true }),
  ).toHaveCount(templates.length - 1)

  // Search and the filter menus work in the list too.
  const search = page.getByRole('searchbox', { name: 'Search agents' })
  await search.fill('contract')
  await expect(rows).toHaveCount(1)
  await expect(rows.first()).toContainText(finance.label)
  await expect(results).toHaveText('1 agent')
  await search.fill('')
  await expect(rows).toHaveCount(templates.length)
  const strip = page.locator('.library-filter-strip')
  await expect(strip.locator('.library-filter-menu > summary')).toHaveText([
    'Sector and industry',
    'Task',
    'Readiness',
    'Focus or preview',
    'Works with',
  ])
  const crossSectorCount = templates.filter(
    (item) => item.sector.id === 'cross-sector',
  ).length
  await strip.locator('.library-filter-menu > summary').first().click()
  await strip
    .locator('.library-facet')
    .filter({
      has: page.getByText('Works in any sector', { exact: true }),
    })
    .click()
  await expect(rows).toHaveCount(crossSectorCount)
  await expect(results).toHaveText(`${crossSectorCount} agents`)
  await expect(
    strip.locator('.library-filter-menu > summary strong'),
  ).toHaveText('Works in any sector')
  await page.keyboard.press('Escape')
  await strip.getByRole('button', { name: 'Clear filters' }).click()
  await expect(rows).toHaveCount(templates.length)

  // Opening an agent and coming back keeps the list.
  await row.getByRole('button', { name: support.label }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: support.label, exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Back to all agents' }).click()
  await expect(rows).toHaveCount(templates.length)

  // Try in Chat loads the sample and sends nothing.
  await row.getByRole('button', { name: 'Try in Chat' }).click()
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await expect(editor).toHaveValue(support.sample_input)
  expect(state.chat).toHaveLength(0)
  // An unsent draft would make the reload below ask before leaving.
  await editor.fill('')

  await workspaceNav(page)
    .getByRole('button', { name: /^Agents/ })
    .click()
  await page.reload()
  await expect(listButton).toHaveAttribute('aria-pressed', 'true')
  await expect(rows).toHaveCount(templates.length)
  await cardsButton.click()
  await expect(cards).toHaveCount(templates.length)
  await expect(table).toHaveCount(0)
  expect(await stored()).toBe('cards')
  await page.reload()
  await expect(cardsButton).toHaveAttribute('aria-pressed', 'true')
  await expect(cards).toHaveCount(templates.length)
  expect(state.drafts).toBe(0)
  expect(state.creations).toBe(0)
})

test('the search hint fits inside the search box', async ({ page }) => {
  await openLibrary(page)
  const search = page.getByRole('searchbox', { name: 'Search agents' })
  await expect(search).toBeVisible()
  const { hint, room } = await search.evaluate((input: HTMLInputElement) => {
    const style = getComputedStyle(input)
    const probe = document.createElement('span')
    probe.textContent = input.placeholder
    probe.style.cssText = 'position:absolute;visibility:hidden;white-space:pre'
    probe.style.font = style.font
    input.parentElement!.append(probe)
    const hint = probe.getBoundingClientRect().width
    probe.remove()
    return {
      hint,
      room:
        input.clientWidth -
        parseFloat(style.paddingLeft) -
        parseFloat(style.paddingRight),
    }
  })
  expect(hint).toBeGreaterThan(0)
  expect(hint).toBeLessThanOrEqual(room)
})

test('sector and industry are one list that opens a sector to show its industries', async ({
  page,
}) => {
  await openLibrary(page)
  const cards = page.locator('.library-card')
  const strip = page.locator('.library-filter-strip')
  const sectorMenu = strip.locator('.library-filter-menu').first()
  await sectorMenu.locator('> summary').click()
  const facet = (name: string) =>
    sectorMenu
      .locator('.library-facet')
      .filter({ has: page.getByText(name, { exact: true }) })
  const inSector = (id: string) =>
    templates.filter((item) => item.sector.id === id)
  const industriesIn = (id: string) => [
    ...new Set(inSector(id).map((item) => item.industry.label)),
  ]
  const crossSector = catalog.facets.sectors.find(
    (item: { id: string }) => item.id === 'cross-sector',
  ).label
  const sectorIndustries = industriesIn('cross-sector')
  const chosen = inSector('cross-sector').find(
    (item) => item.industry.id === 'finance',
  )!.industry
  const second = inSector('cross-sector').find(
    (item) => item.industry.id === 'field-operations',
  )!.industry

  await expect(strip.locator('.library-filter-menu')).toHaveCount(5)
  await expect(sectorMenu.locator('.library-facet[data-nested]')).toHaveCount(0)
  await expect(facet(chosen.label)).toHaveCount(0)
  await expect(facet(crossSector)).toHaveAttribute('aria-expanded', 'false')

  await facet(crossSector).click()
  await expect(facet(crossSector)).toHaveAttribute('aria-pressed', 'true')
  await expect(facet(crossSector)).toHaveAttribute('aria-expanded', 'true')
  const industries = sectorMenu.getByRole('group', {
    name: `Industries in ${crossSector}`,
  })
  await expect(industries.locator('.library-facet')).toHaveCount(
    sectorIndustries.length,
  )
  await expect(cards).toHaveCount(inSector('cross-sector').length)

  await facet(chosen.label).click()
  const financeCount = templates.filter(
    (item) => item.industry.id === chosen.id,
  ).length
  await expect(facet(chosen.label)).toHaveAttribute('aria-pressed', 'true')
  await expect(facet(crossSector)).toHaveAttribute('aria-pressed', 'false')
  await expect(facet(crossSector)).toHaveAttribute('aria-expanded', 'true')
  await expect(cards).toHaveCount(financeCount)
  for (const card of await cards.all())
    await expect(card).toContainText(chosen.label)
  await expect(
    page.getByRole('heading', { level: 2, name: /agents?$/ }),
  ).toHaveText(`${financeCount} ${financeCount === 1 ? 'agent' : 'agents'}`)

  await facet(second.label).click()
  const fieldCount = templates.filter(
    (item) => item.industry.id === second.id,
  ).length
  await expect(facet(second.label)).toHaveAttribute('aria-pressed', 'true')
  await expect(facet(chosen.label)).toHaveAttribute('aria-pressed', 'false')
  await expect(cards).toHaveCount(fieldCount)

  await page.keyboard.press('Escape')
  await strip.getByRole('button', { name: 'Clear filters' }).click()
  await expect(cards).toHaveCount(templates.length)
})

test('the horizontal filter strip fits compact windows cleanly with zero overflow', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1028, height: 720 })
  await openLibrary(page)
  const strip = page.locator('.library-filter-strip')
  await expect(strip).toBeVisible()
  await expect(page.locator('.library-filters')).toHaveCount(0)
  await expectFitsViewport(page)
  const firstMenu = strip.locator('.library-filter-menu').first()
  await firstMenu.locator('> summary').click()
  await expect(firstMenu).toHaveAttribute('open', '')
  await page.keyboard.press('Escape')
  await expect(firstMenu).not.toHaveAttribute('open', '')
})
