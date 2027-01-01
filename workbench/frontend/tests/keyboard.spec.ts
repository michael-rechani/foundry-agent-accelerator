import { type Page, expect, test } from '@playwright/test'
import { guidedReview, registry } from './fixtures'
import { seedAppearance } from './helpers/appearance'
import { catalog, scorecards } from './helpers/catalog'
import { labConfig } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import { openWorkspace } from './helpers/chat-lab'
import { mockEvaluate } from './helpers/evaluate-api'
import { benchmarkPage, openSection, workspaceNav } from './helpers/navigation'

test('existing navigation drawer excludes hidden controls and restores focus on close', async ({
  page,
}) => {
  // Exercise the existing desktop drawer boundary, not a phone layout/project.
  await page.setViewportSize({ width: 860, height: 1000 })
  const state = await openWorkspace(page)
  await mockEvaluate(page)
  const settings = await page.evaluate(() =>
    JSON.stringify({ ...localStorage }),
  )
  const sidebar = page.locator('#workspace-sidebar')
  const toggle = page.locator('.nav-menu-toggle')
  const close = sidebar.locator('.sidebar-close')
  const footer = sidebar.getByRole('switch', { name: /Developer tools/ })

  await expect(sidebar).toBeHidden()
  await expect(workspaceNav(page)).toHaveCount(0)
  await toggle.focus()
  for (let index = 0; index < 18; index++) {
    await page.keyboard.press('Tab')
    expect(
      await sidebar.evaluate((node) => node.contains(document.activeElement)),
    ).toBe(false)
  }

  await toggle.focus()
  await page.keyboard.press('Enter')
  await expect(sidebar).toHaveAttribute('aria-modal', 'true')
  await expect(close).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(footer).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(close).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(sidebar).toBeHidden()
  await expect(toggle).toBeFocused()

  for (const method of ['close button', 'backdrop', 'toggle']) {
    await page.keyboard.press('Enter')
    await expect(close).toBeFocused()
    if (method === 'close button') await page.keyboard.press('Enter')
    else if (method === 'backdrop')
      await page
        .locator('.sidebar-backdrop')
        .click({ position: { x: 800, y: 500 } })
    else await toggle.evaluate((node: HTMLButtonElement) => node.click())
    await expect(sidebar).toBeHidden()
    await expect(toggle).toBeFocused()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  }

  await page.keyboard.press('Enter')
  await openSection(page, 'Benchmarks')
  await benchmarkPage(page, 'Overview').click()
  await expect(sidebar).toBeHidden()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Benchmarks' }),
  ).toBeFocused()
  await toggle.focus()
  await page.keyboard.press('Enter')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await expect(workspaceNav(page)).toBeVisible()
  await expect(sidebar).not.toHaveAttribute('aria-modal', 'true')
  await expect(close).toBeHidden()
  await footer.focus()
  await page.keyboard.press('Tab')
  expect(
    await sidebar.evaluate((node) => node.contains(document.activeElement)),
  ).toBe(false)
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage }))).toBe(
    settings,
  )
  expect(state.requests).toEqual([])
})

// Keyboard use of the agent switcher, checked in every Look. Only mocked local
// requests are used.
const looks = ['classic', 'aurora', 'console'] as const

const caseHelper = registry.find(
  (item) => item.id === 'finance-contract-control',
)!

async function open(page: Page, look: (typeof looks)[number], hash = '#chat') {
  await seedAppearance(page, { mode: 'light', accent: 'foundry', look })
  await mockApi(page, ({ path, respond }) => {
    if (path === '/api/config')
      return respond(
        labConfig({
          agents: [guidedReview, caseHelper],
          reviews_enabled: false,
        }),
      )
    if (path === '/api/agent-templates') return respond(catalog)
    if (path === '/api/agent-scorecards') return respond(scorecards)
    if (path === '/api/agents') return respond({ items: [], limit: 5 })
    return respond({ error: 'not_found' }, 404)
  })
  await page.goto('/' + hash)
  await expect(page.locator('html')).toHaveAttribute('data-look', look)
}

for (const look of looks) {
  test(`agent switcher traps focus and returns it in the ${look} look`, async ({
    page,
  }) => {
    await open(page, look, '#chat')
    const trigger = page.locator('.agent-picker')
    await expect(trigger.locator('.agent-name')).toHaveText(guidedReview.label)
    const dialog = page.getByRole('dialog', { name: 'Choose an agent' })
    const stops = dialog.locator('input:not(:disabled), button:not(:disabled)')
    const focusedStop = async () =>
      stops.evaluateAll((elements) =>
        elements.indexOf(document.activeElement as HTMLElement),
      )

    // Open with the keyboard; focus moves to the search box.
    await trigger.focus()
    await page.keyboard.press('Enter')
    await expect(dialog).toBeVisible()
    await expect(dialog).toHaveAttribute('aria-modal', 'true')
    await expect(trigger).toHaveAttribute('aria-expanded', 'true')
    await expect(dialog.getByRole('searchbox')).toBeFocused()
    const count = await stops.count()
    expect(count).toBeGreaterThanOrEqual(4)

    // Tab never leaves the dialog and wraps from the last stop to the first.
    for (let step = 1; step < count; step++) {
      await page.keyboard.press('Tab')
      expect(await focusedStop()).toBe(step)
    }
    await expect(
      dialog.getByRole('button', { name: 'Browse agents' }),
    ).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(dialog.getByRole('searchbox')).toBeFocused()

    // Shift+Tab wraps backwards from the first stop to the last.
    await page.keyboard.press('Shift+Tab')
    expect(await focusedStop()).toBe(count - 1)
    await page.keyboard.press('Shift+Tab')
    expect(await focusedStop()).toBe(count - 2)

    // Escape closes the dialog and puts focus back on the trigger.
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(trigger).toBeFocused()
    await expect(trigger).toHaveAttribute('aria-expanded', 'false')

    // Choosing an agent also returns focus to the trigger.
    await page.keyboard.press('Enter')
    await expect(dialog).toBeVisible()
    await page.keyboard.press('Tab')
    await expect(
      dialog.getByRole('button', { name: new RegExp(guidedReview.label) }),
    ).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(
      dialog.getByRole('button', { name: new RegExp(caseHelper.label) }),
    ).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(dialog).toHaveCount(0)
    await expect(trigger.locator('.agent-name')).toHaveText(caseHelper.label)
    await expect(trigger).toBeFocused()

    // Escape still works after clicking an inert part of the dialog.
    await page.keyboard.press('Enter')
    await expect(dialog).toBeVisible()
    await dialog.locator('h2').first().click()
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(trigger).toBeFocused()
  })
}

test('agent switcher keeps focus inside when a search leaves few results', async ({
  page,
}) => {
  await open(page, 'classic', '#chat')
  const trigger = page.locator('.agent-picker')
  const dialog = page.getByRole('dialog', { name: 'Choose an agent' })
  await trigger.click()
  const search = dialog.getByRole('searchbox')
  await expect(search).toBeFocused()
  await search.fill(caseHelper.label)
  await expect(
    dialog.getByRole('button', { name: new RegExp(guidedReview.label) }),
  ).toHaveCount(0)
  const option = dialog.getByRole('button', {
    name: new RegExp(caseHelper.label),
  })
  const browse = dialog.getByRole('button', {
    name: 'Browse agents',
  })
  await page.keyboard.press('Tab')
  await expect(option).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(browse).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(search).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(browse).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(dialog).toHaveCount(0)
  await expect(page).toHaveURL(/#library$/)
})
