import { expect, test } from '@playwright/test'
import { seedAppearance } from './helpers/appearance'
import { openLibrary } from './helpers/library-lab'
import { expectFitsViewport } from './helpers/layout'
import { buildNav, workspaceNav } from './helpers/navigation'

for (const look of ['classic', 'aurora', 'console'] as const) {
  test(`mobile drawer and narrow layout stay uncluttered in ${look} look`, async ({
    page,
  }) => {
    await seedAppearance(page, { mode: 'light', look, accent: 'foundry' })
    await page.setViewportSize({ width: 420, height: 844 })
    await openLibrary(page, { hash: '#chat' })

    const sidebar = page.locator('.chat-sidebar')
    const menuButton = page.getByRole('button', { name: 'Open navigation' })
    await expect(menuButton).toBeVisible()
    await expect(menuButton).toHaveAttribute('aria-expanded', 'false')

    // Sidebar is slid off-canvas at <= 860px (even in Aurora look).
    const hiddenBox = await sidebar.boundingBox()
    expect(hiddenBox && hiddenBox.x + hiddenBox.width).toBeLessThanOrEqual(2)
    await expectFitsViewport(page)

    // Composer fills the narrow viewport cleanly without crowding.
    const editor = page.getByRole('textbox', { name: 'Message', exact: true })
    await expect(editor).toBeVisible()
    const editorBox = (await editor.boundingBox())!
    expect(editorBox.width).toBeGreaterThan(240)

    // Open mobile drawer via topbar menu button, then close with Escape.
    await menuButton.click()
    await expect(menuButton).toHaveAttribute('aria-expanded', 'true')
    await expect
      .poll(async () => (await sidebar.boundingBox())?.x ?? -999)
      .toBeGreaterThanOrEqual(-1)
    const openBox = (await sidebar.boundingBox())!
    expect(openBox.x).toBeLessThanOrEqual(1)

    await page.keyboard.press('Escape')
    await expect(menuButton).toHaveAttribute('aria-expanded', 'false')

    // Open again, navigate to Build your own, and confirm drawer auto-closes.
    await menuButton.click()
    await expect
      .poll(async () => (await sidebar.boundingBox())?.x ?? -999)
      .toBeGreaterThanOrEqual(-1)
    await workspaceNav(page)
      .getByRole('button', { name: /^Build your own/ })
      .click()
    await expect(menuButton).toHaveAttribute('aria-expanded', 'false')
    await expect(
      page.getByRole('heading', {
        level: 1,
        name: 'Create from a template',
      }),
    ).toBeVisible()
    await expect(buildNav(page)).toBeVisible()
    await expectFitsViewport(page)

    // Open drawer and dismiss via backdrop click.
    await menuButton.click()
    await expect
      .poll(async () => (await sidebar.boundingBox())?.x ?? -999)
      .toBeGreaterThanOrEqual(-1)
    await page
      .locator('.sidebar-backdrop')
      .click({ position: { x: 380, y: 200 } })
    await expect(menuButton).toHaveAttribute('aria-expanded', 'false')

    // Open drawer and dismiss via the close button inside the drawer.
    await menuButton.click()
    await expect
      .poll(async () => (await sidebar.boundingBox())?.x ?? -999)
      .toBeGreaterThanOrEqual(-1)
    await sidebar.getByRole('button', { name: 'Close navigation' }).click()
    await expect(menuButton).toHaveAttribute('aria-expanded', 'false')
  })
}

test('desktop hides mobile drawer toggle and close button', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await openLibrary(page, { hash: '#chat' })
  await expect(page.locator('.nav-menu-toggle')).toBeHidden()
  await expect(page.locator('.sidebar-close')).toBeHidden()
})

test('375px and 768px viewports have no horizontal overflow or topbar overlap', async ({
  page,
}) => {
  for (const width of [375, 768]) {
    await page.setViewportSize({ width, height: 800 })
    await openLibrary(page, { hash: '#chat' })
    await expectFitsViewport(page)

    const topbar = page.locator('.chat-topbar')
    const topbarBox = (await topbar.boundingBox())!
    expect(topbarBox.width).toBeLessThanOrEqual(width + 1)

    // Topbar left controls and right controls do not overlap horizontally.
    const leftBox = (await page.locator('.topbar-lead').boundingBox())!
    const rightBox = (await page.locator('.topbar-actions').boundingBox())!
    expect(leftBox.x + leftBox.width).toBeLessThanOrEqual(rightBox.x + 2)

    await page.evaluate(() => {
      window.location.hash = '#create'
    })
    await expect(
      page.getByRole('heading', { level: 1, name: 'Create from a template' }),
    ).toBeVisible()
    await expectFitsViewport(page)
  }
})

test('390px viewport keeps Voice Live role pills, breadcrumbs, and all 3 Build tabs within bounds', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await openLibrary(page, { hash: '#voice', libraryPreview: true })
  await expect(
    page.getByRole('heading', { level: 1, name: /Voice Live/i }),
  ).toBeVisible()
  await expectFitsViewport(page)

  // Every Voice Live role pill stays inside its card right edge.
  const voiceOverflow = await page.evaluate(() => {
    return Array.from(document.querySelectorAll('.voice-agent-card')).map(
      (card) => {
        const cardRect = card.getBoundingClientRect()
        const role = card.querySelector('.voice-agent-role')
        const roleRect = role?.getBoundingClientRect()
        return {
          cardOverflowViewport: cardRect.right > window.innerWidth + 1,
          roleOverflowCard: roleRect
            ? roleRect.right > cardRect.right + 1
            : false,
        }
      },
    )
  })
  expect(voiceOverflow.length).toBeGreaterThanOrEqual(2)
  for (const item of voiceOverflow) {
    expect(item.cardOverflowViewport).toBe(false)
    expect(item.roleOverflowCard).toBe(false)
  }

  // Breadcrumb current item uses block ellipsis and never overlaps topbar actions.
  await page.evaluate(() => {
    window.location.hash = '#build'
  })
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toBeVisible()
  await expectFitsViewport(page)
  const crumbMetrics = await page.evaluate(() => {
    const current = document.querySelector('.topbar-crumbs li[aria-current]')!
    const style = getComputedStyle(current)
    const lead = document.querySelector('.topbar-lead')!.getBoundingClientRect()
    const actions = document
      .querySelector('.topbar-actions')!
      .getBoundingClientRect()
    return {
      display: style.display,
      textOverflow: style.textOverflow,
      overlapsActions: lead.right > actions.left + 2,
    }
  })
  expect(crumbMetrics.display).toBe('block')
  expect(crumbMetrics.textOverflow).toBe('ellipsis')
  expect(crumbMetrics.overlapsActions).toBe(false)

  // All 3 Build sub-tabs remain completely visible inside 390px without clipping Published off-screen.
  await page.evaluate(() => {
    window.location.hash = '#create'
  })
  await expect(
    page.getByRole('heading', { level: 1, name: 'Create from a template' }),
  ).toBeVisible()
  await expectFitsViewport(page)
  const tabBounds = await page.evaluate(() =>
    Array.from(document.querySelectorAll('.mode-subbar-tabs button')).map(
      (btn) => {
        const rect = btn.getBoundingClientRect()
        return {
          text: btn.textContent?.trim() ?? '',
          left: rect.left,
          right: rect.right,
          fitsViewport: rect.left >= -1 && rect.right <= window.innerWidth + 1,
        }
      },
    ),
  )
  expect(tabBounds.length).toBe(3)
  for (const tab of tabBounds) {
    expect(tab.fitsViewport, `Build tab "${tab.text}" clipped`).toBe(true)
  }
})
