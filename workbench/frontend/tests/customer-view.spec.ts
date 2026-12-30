import { type Page, expect, test } from '@playwright/test'
import { guidedReview } from './fixtures'
import { catalog, scorecards } from './helpers/catalog'
import { foundryPortal, labConfig } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import {
  benchmarkPage,
  hoodSwitch,
  openChat,
  openPerformance,
  primaryNavItems,
  waitForLab,
  workspaceNav,
} from './helpers/navigation'
import { type Config } from '../src/workspace-config'

// Start without the stored switch, as a first-time visitor would.
test.use({ storageState: { cookies: [], origins: [] } })

async function openCustomerView(page: Page, overrides: Partial<Config> = {}) {
  const config = labConfig({ reviews_enabled: false, ...overrides })
  await mockApi(page, ({ path, respond }) => {
    if (path === '/api/config') return respond(config)
    if (path === '/api/agent-templates') return respond(catalog)
    if (path === '/api/agent-scorecards') return respond(scorecards)
    return respond({ error: 'not_found' }, 404)
  })
  await page.goto('/#chat')
  await waitForLab(page)
}

test('the customer view keeps Troubleshoot visible in primary nav and hides developer diagnostics until Under the hood is on', async ({
  page,
}) => {
  await openCustomerView(page)
  await expect(hoodSwitch(page)).not.toBeChecked()
  const sections = ['Benchmarks', 'Agents', 'Chat', 'Troubleshoot']
  await expect(workspaceNav(page).locator('.nav-section-label')).toHaveText(
    sections,
  )
  await expect(primaryNavItems(page)).toContainText([
    'Overview',
    'Results',
    'Compare',
    'Trends',
    'Browse agents',
    'Conversation',
    'Voice Live',
    'Live map',
    'Performance & pricing',
    'Architecture',
  ])
  const developer = workspaceNav(page).getByRole('group', {
    name: 'Developer tools',
  })
  await expect(developer).toHaveCount(0)
  for (const name of ['Request log', 'Projects', 'Add-ons'])
    await expect(workspaceNav(page).getByRole('button', { name })).toHaveCount(
      0,
    )

  await hoodSwitch(page).check()
  await expect(workspaceNav(page).locator('.nav-section-label')).toHaveText([
    ...sections,
    'Developer tools',
  ])
  await expect(
    workspaceNav(page)
      .getByRole('group', { name: 'Developer tools' })
      .getByRole('button'),
  ).toHaveText(['Operations', /^Request log/])

  await page.reload()
  await expect(hoodSwitch(page)).toBeChecked()

  await openPerformance(page)
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Troubleshoot\s*Performance & pricing/)
  await workspaceNav(page)
    .getByRole('button', { name: /^Request log/ })
    .click()
  await hoodSwitch(page).uncheck()
  await expect(benchmarkPage(page, 'Overview')).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Request log' }),
  ).toHaveCount(0)
  expect(
    await page.evaluate(() =>
      localStorage.getItem('ai-foundry-lab-under-the-hood'),
    ),
  ).toBe('0')
})

test('Foundry setup links appear under the hood while agent trace links stay visible', async ({
  page,
}) => {
  await openCustomerView(page, { foundry_portal: foundryPortal })
  const projectLink = page.getByRole('link', {
    name: /Open project in Foundry/,
  })
  await expect(projectLink).toHaveCount(0)

  await hoodSwitch(page).check()
  await expect(projectLink).toHaveAttribute('href', foundryPortal)
  await expect(projectLink).toHaveAttribute('target', '_blank')
  await expect(projectLink).toHaveAttribute('rel', 'noopener noreferrer')

  await openPerformance(page)
  await expect(page.locator('.foundry-note').getByRole('link')).toHaveAttribute(
    'href',
    foundryPortal,
  )
  await workspaceNav(page)
    .getByRole('button', { name: /^Request log/ })
    .click()
  await expect(page.locator('.foundry-note').getByRole('link')).toHaveAttribute(
    'href',
    foundryPortal,
  )

  await openChat(page)
  await page.locator('.agent-about > summary').click()
  const runtime = page.locator('.agent-info-panel .catalog-runtime')
  await runtime.getByText('Developer setup details').click()
  await expect(runtime.getByRole('link').first()).toHaveAttribute(
    'href',
    `${foundryPortal}/build/agents/${guidedReview.agent}/build`,
  )
  await expect(runtime.getByRole('link')).toHaveCount(
    1 + Object.keys(guidedReview.tools).length,
  )

  await hoodSwitch(page).uncheck()
  await expect(projectLink).toHaveCount(0)
  await expect(runtime).toBeHidden()
  await expect(
    page.locator('.agent-info-panel').getByRole('link', {
      name: /See traces in Foundry/,
    }),
  ).toBeVisible()
})
