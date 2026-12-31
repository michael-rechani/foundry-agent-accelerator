// Captures the Lab screens shown on the public front page, with sample data.
// Run with: npm run screenshots:front
import { expect, test, type Locator, type Page } from '@playwright/test'
import { openWorkspace } from '../helpers/chat-lab'
import { comparisons, mockComparisons } from '../helpers/compare-api'
import { mockEvaluate } from '../helpers/evaluate-api'
import {
  benchmarkPage,
  openSetupStep,
  workspaceNav,
} from '../helpers/navigation'

// Every screen is the whole Lab window at this size, so the menu shows. It is
// narrow enough for Configure to be one column, with nothing cut off beside it.
test.use({
  storageState: { cookies: [], origins: [] },
  viewport: { width: 960, height: 688 },
  deviceScaleFactor: 1.6875,
})

const version = { version: '2', kind: 'prompt', model: 'gpt-4.1' }
const agent = 'customer-support-escalation-agent'
const discovered = {
  foundryAgents: [{ name: agent, kind: 'prompt', latestVersion: '3' }],
  foundryVersions: [{ ...version, version: '3' }, version],
}

// The shared fixture calls its agent "Support agent"; show it under the sample's name.
const sampleNamed = <T>(data: T): T =>
  JSON.parse(
    JSON.stringify(data).replaceAll('Support agent', 'Customer Support'),
  )

// The shared fixture names no checks. Name the one its failures describe,
// "missed the expected point", so no row reads "Check not recorded".
function nameChecks(response: Record<string, unknown>) {
  const report = response.report as {
    results: {
      case_measurements: { passed: boolean; checks?: unknown }[]
    }[]
  }
  for (const result of report.results)
    for (const item of result.case_measurements)
      item.checks = [{ check: 'expected_point', passed: item.passed }]
}

// The Lab window in the Classic look, its page scrolled so `top` is near the top.
async function captureWindow(page: Page, top: Locator, name: string) {
  await expect(workspaceNav(page)).toBeVisible()
  await page.evaluate(() => {
    document.documentElement.dataset.look = 'classic'
    ;(document.activeElement as HTMLElement | null)?.blur()
  })
  await page.mouse.move(0, 0)
  await top.evaluate((element) => {
    // Scroll only the page pane; scrolling the shell would move the menu.
    let pane = element.parentElement
    while (
      pane &&
      !(
        /auto|scroll/.test(getComputedStyle(pane).overflowY) &&
        pane.scrollHeight > pane.clientHeight
      )
    )
      pane = pane.parentElement
    if (!pane) return
    const sticky = pane.getBoundingClientRect().top + 16
    pane.scrollTop += element.getBoundingClientRect().top - sticky
  })
  await page.screenshot({
    path: `front/screens/${name}.png`,
    animations: 'disabled',
  })
}

for (const theme of ['light', 'dark'] as const) {
  test(`front page screens, ${theme}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
    await openWorkspace(page)
    await mockEvaluate(page, discovered)
    await openSetupStep(page, 'Connect')
    await page
      .getByRole('combobox', { name: 'Foundry agent', exact: true })
      .selectOption(agent)
    await page
      .getByRole('combobox', { name: 'Pinned version', exact: true })
      .selectOption('2')
    await captureWindow(
      page,
      page.getByRole('heading', { level: 1 }),
      `connect-${theme}`,
    )

    await page.getByRole('button', { name: 'Continue to Configure' }).click()
    await page
      .getByRole('textbox', { name: 'Your own test questions', exact: true })
      .fill('What is the refund policy?\nWhen should I escalate?')
    await page
      .getByLabel('Words the answer must contain for question 1 (optional)')
      .fill('Refunds require a receipt.')
    await captureWindow(
      page,
      page.getByRole('region', { name: 'Write your questions' }),
      `test-${theme}`,
    )

    await mockComparisons(page, {
      runs: sampleNamed(comparisons.runs),
      edit: (response) => {
        Object.assign(response, sampleNamed(response))
        nameChecks(response)
      },
    })
    await benchmarkPage(page, 'Compare').click()
    for (const label of ['Customer Support v2', 'Customer Support v1'])
      await page
        .getByRole('checkbox', { name: new RegExp(`^Pick ${label} Jun`) })
        .check()
    await page.getByRole('button', { name: 'Compare 2 runs' }).click()
    await captureWindow(
      page,
      page.getByRole('tablist', { name: 'Comparison views' }),
      `compare-${theme}`,
    )
    await captureWindow(
      page,
      page.getByRole('heading', { name: 'What changed, test by test' }),
      `changes-${theme}`,
    )
  })
}
