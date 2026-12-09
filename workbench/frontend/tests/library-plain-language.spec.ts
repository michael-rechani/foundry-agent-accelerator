import { expect, test } from '@playwright/test'
import { support } from './helpers/catalog'
import { openAgent, openLibrary } from './helpers/library-lab'

test('the library hero uses plain language and keeps the layout uncluttered', async ({
  page,
}) => {
  await openLibrary(page, { ready: true })
  await expect(page.locator('.library-hero h1')).toHaveText('Agent library')
  await expect(page.locator('.library-hero p')).toContainText(
    'starter blueprints and ready-to-use agents',
  )
  await expect(page.locator('.library-path')).toHaveCount(0)
})

test('an agent page has no amber review banner and keeps badges uncluttered', async ({
  page,
}) => {
  await openLibrary(page)
  await openAgent(page, support.label)
  await expect(page.locator('.library-progress')).toHaveCount(0)
  const badges = page.locator('.library-badges')
  await expect(badges).not.toContainText('Featured agent')
  await expect(badges).not.toContainText('Looks up sample data')
  await expect(badges).not.toContainText(/sample data/i)
  await expect(
    page.getByRole('tab', { name: 'Take it to Foundry' }),
  ).toHaveAttribute('title', /your own Microsoft Foundry project/)
})

test('the catalog omits sample-data and Lab jargon pills', async ({ page }) => {
  await openLibrary(page)
  const main = page.getByRole('main')
  await expect(main).not.toContainText('Focus agent')
  await expect(main).not.toContainText('Sample lookups')
  await expect(main).not.toContainText('Looks up sample data')
  await expect(main).not.toContainText('Sample data · Ready to try')
  await expect(
    page.locator('.library-card', { hasText: 'Featured agent' }),
  ).toHaveCount(0)
  await expect(
    page.locator('.library-badge', { hasText: 'Featured agent' }),
  ).toHaveCount(0)
})

test('an open agent page labels its own tabs apart from the Agents tabs', async ({
  page,
}) => {
  await openLibrary(page)
  const library = page.getByRole('navigation', { name: 'Agents' })
  await openAgent(page, support.label)
  await expect(library).toBeVisible()
  await expect(page.locator('.library-tabs-label')).toHaveText(
    `More about ${support.label}`,
  )
  await expect(
    page.getByRole('tablist', { name: 'Agent details' }),
  ).toBeVisible()
})
