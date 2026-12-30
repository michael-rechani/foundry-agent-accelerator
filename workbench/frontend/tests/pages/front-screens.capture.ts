// Captures the Lab screens shown on the public front page, with sample data.
// Run with: npm run screenshots:front
import { test, type Page } from '@playwright/test'
import { openWorkspace } from '../helpers/chat-lab'
import { mockComparisons } from '../helpers/compare-api'
import { mockEvaluate } from '../helpers/evaluate-api'
import { benchmarkNav, openBenchmarks } from '../helpers/navigation'

const size = { width: 1180, height: 1100 }
test.use({
  storageState: { cookies: [], origins: [] },
  viewport: size,
  deviceScaleFactor: 1.5,
})

const version = { version: '2', kind: 'prompt', model: 'gpt-4.1' }
const discovered = {
  foundryAgents: [
    { name: 'support-agent', kind: 'prompt', latestVersion: '3' },
  ],
  foundryVersions: [{ ...version, version: '3' }, version],
}

async function prepare(page: Page) {
  await page.evaluate(() => {
    document.documentElement.dataset.look = 'aurora'
    ;(document.activeElement as HTMLElement | null)?.blur()
  })
  await page.mouse.move(0, 0)
}

async function captureConnect(page: Page, name: string) {
  await prepare(page)
  const main = (await page.getByRole('main').boundingBox())!
  await page.screenshot({
    path: `front/screens/${name}.png`,
    animations: 'disabled',
    clip: { x: main.x + 8, y: main.y + 28, width: 788, height: 562 },
  })
}

// One section of a longer results page, found by its heading.
async function captureSection(page: Page, name: string, title: string) {
  await prepare(page)
  const heading = page.getByRole('heading', { name: title })
  await page
    .locator('section', { has: heading })
    .last()
    .screenshot({
      path: `front/screens/${name}.png`,
      animations: 'disabled',
    })
}

for (const theme of ['light', 'dark'] as const) {
  test(`front page screens, ${theme}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
    await openWorkspace(page)
    await mockEvaluate(page, discovered)
    await openBenchmarks(page)
    await benchmarkNav(page).getByRole('link', { name: 'Connect' }).click()
    await page
      .getByRole('combobox', { name: 'Foundry agent', exact: true })
      .selectOption('support-agent')
    await page
      .getByRole('combobox', { name: 'Pinned version', exact: true })
      .selectOption('2')
    await captureConnect(page, `connect-${theme}`)

    await page.getByRole('button', { name: 'Continue to Configure' }).click()
    await page
      .getByRole('textbox', { name: 'Your own test questions', exact: true })
      .fill('What is the refund policy?\nWhen should I escalate?')
    await page
      .getByLabel('Words the answer must contain for question 1 (optional)')
      .fill('Refunds require a receipt.')
    await captureSection(page, `test-${theme}`, 'Write your questions')

    await mockComparisons(page)
    await benchmarkNav(page)
      .getByRole('link', { name: 'Compare', exact: true })
      .click()
    for (const label of ['Support agent v2', 'Support agent v1'])
      await page
        .getByRole('checkbox', { name: new RegExp(`^Pick ${label} Jun`) })
        .check()
    await page.getByRole('button', { name: 'Compare 2 runs' }).click()
    await captureSection(
      page,
      `compare-${theme}`,
      'Changes against the baseline',
    )
    await captureSection(page, `cases-${theme}`, 'Cases that changed')
  })
}
