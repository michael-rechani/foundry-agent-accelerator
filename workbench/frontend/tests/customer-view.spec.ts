import { type Page, expect, test } from '@playwright/test'
import { guidedReview } from './fixtures'
import { catalog, scorecards } from './helpers/catalog'
import { foundryPortal, labConfig } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import {
  hoodSwitch,
  openChat,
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
  await expect(workspaceNav(page).locator('.nav-section-label')).toHaveCount(0)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Troubleshoot',
      exact: true,
    }),
  ).toBeVisible()
  for (const name of [
    'Overview',
    'Performance & pricing',
    'Experiments',
    'Request log',
    'Projects',
    'Add-ons',
  ])
    await expect(workspaceNav(page).getByRole('button', { name })).toHaveCount(
      0,
    )

  await hoodSwitch(page).check()
  await expect(workspaceNav(page).locator('.nav-section-label')).toHaveText([
    'Diagnostics',
  ])
  await expect(
    workspaceNav(page)
      .getByRole('group', { name: 'Diagnostics' })
      .getByRole('button'),
  ).toHaveText([
    'Overview',
    'Performance & pricing',
    'Experiments',
    /^Request log/,
  ])

  await page.reload()
  await expect(hoodSwitch(page)).toBeChecked()

  await workspaceNav(page)
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Developer tools\s*Performance & pricing/)
  await hoodSwitch(page).uncheck()
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Try an agent',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Performance & pricing' }),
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

  await workspaceNav(page)
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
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
