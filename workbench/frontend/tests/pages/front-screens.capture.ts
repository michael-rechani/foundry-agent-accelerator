// Captures the Lab screens shown on the public front page, with sample data.
// Run with: npm run screenshots:front
import { test, type Locator, type Page } from '@playwright/test'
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

// Every step shows one card at the width the front page displays it.
async function captureCard(page: Page, card: Locator, name: string) {
  await page.evaluate(() => {
    document.documentElement.dataset.look = 'classic'
    ;(document.activeElement as HTMLElement | null)?.blur()
  })
  await page.mouse.move(0, 0)
  await card.evaluate((element) => {
    // Hide neighbouring panels so none of them overlaps the widened card.
    for (let node = element; node.parentElement; node = node.parentElement)
      for (const other of node.parentElement.children)
        if (other !== node && other instanceof HTMLElement) {
          other.style.visibility = 'hidden'
          other.dataset.captureHidden = ''
        }
    element.style.boxSizing = 'border-box'
    element.style.width = '752px'
    element.style.maxWidth = 'none'
    element.style.margin = '0'
  })
  await card.screenshot({
    path: `front/screens/${name}.png`,
    animations: 'disabled',
  })
  await page.evaluate(() => {
    for (const element of document.querySelectorAll<HTMLElement>(
      '[data-capture-hidden]',
    )) {
      element.style.visibility = ''
      delete element.dataset.captureHidden
    }
  })
}

// One section of a longer results page, found by its heading.
function section(page: Page, title: string) {
  return page
    .locator('section', {
      has: page.getByRole('heading', { name: title }),
    })
    .last()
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
    await captureCard(
      page,
      page.getByRole('region', { name: 'Connected Foundry project' }),
      `connect-${theme}`,
    )

    await page.getByRole('button', { name: 'Continue to Configure' }).click()
    await page
      .getByRole('textbox', { name: 'Your own test questions', exact: true })
      .fill('What is the refund policy?\nWhen should I escalate?')
    await page
      .getByLabel('Words the answer must contain for question 1 (optional)')
      .fill('Refunds require a receipt.')
    await captureCard(
      page,
      section(page, 'Write your questions'),
      `test-${theme}`,
    )

    await mockComparisons(page)
    await benchmarkNav(page)
      .getByRole('link', { name: 'Compare', exact: true })
      .click()
    for (const label of ['Support agent v2', 'Support agent v1'])
      await page
        .getByRole('checkbox', { name: new RegExp(`^Pick ${label} Jun`) })
        .check()
    await page.getByRole('button', { name: 'Compare 2 runs' }).click()
    await captureCard(
      page,
      section(page, 'Changes against the baseline'),
      `compare-${theme}`,
    )
    await captureCard(
      page,
      section(page, 'Cases that changed'),
      `cases-${theme}`,
    )
  })
}
