import { type Page, expect, test } from '@playwright/test'
import { guidedReview } from './fixtures'
import { catalog, scorecards } from './helpers/catalog'
import { foundryPortal, labConfig } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import {
  benchmarkPage,
  followLink,
  hoodSwitch,
  openChat,
  openHistory,
  openPerformance,
  openRequestLog,
  openSection,
  primaryNavItems,
  sectionToggle,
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
    if (path === '/api/conversations')
      return respond({ items: [], cursor: null })
    return respond({ error: 'not_found' }, 404)
  })
  await page.goto('/#chat')
  await waitForLab(page)
}

test('the customer view has four sections, and developer diagnostics stay hidden until Under the hood is on', async ({
  page,
}) => {
  await openCustomerView(page)
  await expect(hoodSwitch(page)).not.toBeChecked()
  const headers = workspaceNav(page).locator('button.nav-section-label')
  const topLevel = workspaceNav(page).locator(':scope > .nav-section')
  const sections = ['Chat', 'Agents', 'Benchmarks', 'Troubleshoot'] as const
  await expect(headers).toHaveText(
    sections.map((name) => new RegExp(`^${name}`)),
  )
  const pages = {
    Chat: ['Conversation', 'Voice Live'],
    Agents: ['Browse'],
    Benchmarks: ['Overview', 'New benchmark', 'Results', 'Compare', 'Trends'],
    Troubleshoot: ['Live map', 'Performance & pricing', 'Architecture'],
  }
  // Deep link to Chat: only its pages are listed, and browsing never navigates.
  await expect(primaryNavItems(page)).toHaveText(pages.Chat)
  await sectionToggle(page, 'Chat').press('Enter')
  const newChat = workspaceNav(page).getByRole('button', {
    name: 'New chat',
    exact: true,
  })
  await expect(newChat).toHaveText('New chat')
  await newChat.focus()
  for (const name of sections) {
    await page.keyboard.press('Tab')
    await expect(sectionToggle(page, name)).toBeFocused()
  }

  for (const name of sections) {
    await openSection(page, name)
    await expect(sectionToggle(page, name)).toHaveAttribute(
      'aria-expanded',
      'true',
    )
    await expect(primaryNavItems(page)).toContainText(pages[name])
    await expect(primaryNavItems(page)).toHaveCount(pages[name].length)
    await expect(page).toHaveURL(/#chat$/)
  }
  await sectionToggle(page, 'Troubleshoot').press('Enter')
  await expect(primaryNavItems(page)).toHaveCount(0)
  await expect(page).toHaveURL(/#chat$/)
  await expect(sectionToggle(page, 'Chat')).toContainText('current section')

  const developer = workspaceNav(page).getByRole('group', {
    name: 'Developer tools',
  })
  await openSection(page, 'Troubleshoot')
  await expect(developer).toHaveCount(0)
  for (const name of ['Request log', 'Projects', 'Add-ons'])
    await expect(workspaceNav(page).getByRole('button', { name })).toHaveCount(
      0,
    )

  await hoodSwitch(page).check()
  await expect(headers).toHaveCount(5)
  await expect(topLevel).toHaveCount(4)
  await openSection(page, 'Developer tools')
  await expect(developer.getByRole('button')).toHaveText([
    'Developer tools',
    'Operations',
    /^Request log/,
  ])

  await page.reload()
  await expect(hoodSwitch(page)).toBeChecked()

  await openPerformance(page)
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Troubleshoot\s*Performance & pricing/)
  await openSection(page, 'Developer tools')
  await workspaceNav(page)
    .getByRole('button', { name: /^Request log/ })
    .click()
  await hoodSwitch(page).uncheck()
  await expect(benchmarkPage(page, 'Overview')).toHaveAttribute(
    'aria-current',
    'page',
  )
  await openSection(page, 'Troubleshoot')
  await expect(developer).toHaveCount(0)
  expect(
    await page.evaluate(() =>
      localStorage.getItem('ai-foundry-lab-under-the-hood'),
    ),
  ).toBe('0')
})

test('saved chats are available without Developer tools and stay open when it turns off', async ({
  page,
}) => {
  await openCustomerView(page, { history_enabled: true })
  await expect(hoodSwitch(page)).not.toBeChecked()
  await openHistory(page)
  await expect(page).toHaveURL(/#history$/)
  await hoodSwitch(page).check()
  await openSection(page, 'Developer tools')
  await expect(
    workspaceNav(page).getByRole('button', { name: /^Shared history/ }),
  ).toHaveCount(0)
  await hoodSwitch(page).uncheck()
  await expect(page).toHaveURL(/#history$/)
  await page
    .getByRole('navigation', { name: 'Breadcrumb' })
    .getByRole('button', { name: 'Chat', exact: true })
    .click()
  await expect(page).toHaveURL(/#chat$/)
})

test('deep links to Architecture and the request log open their ancestors', async ({
  page,
}) => {
  await openCustomerView(page)

  await followLink(page, '#infrastructure')
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Architecture' }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Troubleshoot\s*Architecture/)

  await followLink(page, '#logs')
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Troubleshoot\s*Developer tools\s*Request log/)
  await expect(
    workspaceNav(page).getByRole('button', { name: /^Request log/ }),
  ).toHaveAttribute('aria-current', 'page')
  await sectionToggle(page, 'Developer tools').click()
  await expect(sectionToggle(page, 'Developer tools')).toContainText(
    'current section',
  )
  await sectionToggle(page, 'Troubleshoot').click()
  await expect(primaryNavItems(page)).toHaveCount(0)
  await expect(page).toHaveURL(/#logs$/)

  // Another deep link into the same page reopens the folded section.
  await followLink(page, '#architecture?trace=one')
  await sectionToggle(page, 'Troubleshoot').click()
  await followLink(page, '#architecture?trace=two')
  await expect(sectionToggle(page, 'Troubleshoot')).toHaveAttribute(
    'aria-expanded',
    'true',
  )

  // A new benchmark's steps belong to Benchmarks.
  await followLink(page, '#benchmarks/run')
  await expect(sectionToggle(page, 'Benchmarks')).toHaveAttribute(
    'aria-expanded',
    'true',
  )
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
  await openRequestLog(page)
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
