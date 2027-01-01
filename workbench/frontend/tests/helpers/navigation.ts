import { expect, type Page } from '@playwright/test'

export const workspaceNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Workspace' })

export type Section =
  'Chat' | 'Agents' | 'Benchmarks' | 'Troubleshoot' | 'Developer tools'

export const sectionToggle = (page: Page, name: Section) =>
  workspaceNav(page).locator('button.nav-section-label', { hasText: name })

// Unfolds a sidebar section so its pages can be reached.
export async function openSection(page: Page, name: Section) {
  if (name === 'Developer tools') await openSection(page, 'Troubleshoot')
  const toggle = sectionToggle(page, name)
  if ((await toggle.getAttribute('aria-expanded')) === 'false')
    await toggle.click()
}

const navGroup = (page: Page, name: string) =>
  workspaceNav(page).getByRole('group', { name, exact: true })

// The Chat group: Conversation, Voice Live, and saved chats when enabled.
export const tryNav = (page: Page) => navGroup(page, 'Chat')

// The Agents group: browse, create and published agents.
export const buildNav = (page: Page) => navGroup(page, 'Agents')

export const benchmarkNav = (page: Page) => navGroup(page, 'Benchmarks')

type BenchmarkPage =
  'Overview' | 'New benchmark' | 'Results' | 'Compare' | 'Trends'

export const benchmarkPage = (page: Page, name: BenchmarkPage) =>
  benchmarkNav(page).getByRole('button', { name, exact: true })

export async function openBenchmarkPage(page: Page, name: BenchmarkPage) {
  await openSection(page, 'Benchmarks')
  await benchmarkPage(page, name).click()
}

export const hoodSwitch = (page: Page) =>
  page.getByRole('switch', { name: /Developer tools/ })

// The pages listed by the open section.
export const primaryNavItems = (page: Page) =>
  workspaceNav(page).locator(
    '.nav-section:not(.nav-sub) > button:not(.nav-section-label)',
  )

export const waitForLab = (page: Page) =>
  expect(page.locator('.chat-topbar')).toBeVisible()

export const openBenchmarks = (page: Page) =>
  openBenchmarkPage(page, 'Overview')

export const newBenchmark = (page: Page) => benchmarkPage(page, 'New benchmark')

// Numbered steps, shown only while setting up a new benchmark.
export const setupSteps = (page: Page) =>
  page.getByRole('navigation', { name: 'New benchmark steps' })

export async function openSetupStep(
  page: Page,
  name: 'Connect' | 'Configure' | 'Run',
) {
  if (!(await setupSteps(page).isVisible()))
    await openBenchmarkPage(page, 'New benchmark')
  await setupSteps(page).getByRole('link', { name, exact: true }).click()
}

export const openEvaluate = (page: Page) => openSetupStep(page, 'Run')

export async function openAgentLibrary(page: Page) {
  await openSection(page, 'Agents')
  await buildNav(page)
    .getByRole('button', { name: 'Browse', exact: true })
    .click()
}

// Returns to the chat page the way a saved link would, keeping the conversation.
export const openChat = (page: Page) => followLink(page, '#chat')

// "New agent" opens the plain-English designer, or the template page without one.
export async function openBuild(page: Page) {
  await openAgentLibrary(page)
  await page.getByRole('button', { name: 'New agent', exact: true }).click()
}

// The empty chat's additional entry points depend on the Lab's capabilities.
export const landingActions = (page: Page) =>
  page.getByRole('region', { name: 'More ways to start' })

// Starts a chat with one named agent from Browse agents.
export async function chatWithAgent(page: Page, label: string) {
  await openAgentLibrary(page)
  await page
    .getByRole('button', { name: `Chat with ${label}`, exact: true })
    .click()
}

// Loads a library agent's example into a new chat without sending it.
export async function tryExampleWithAgent(page: Page, label: string) {
  await openAgentLibrary(page)
  await revealAgentActions(page, label)
  await page
    .getByRole('button', { name: `Try an example with ${label}`, exact: true })
    .or(
      page.getByRole('button', {
        name: `Load example prompt for ${label}`,
        exact: true,
      }),
    )
    .click()
}

export async function revealAgentActions(page: Page, label: string) {
  const details = page
    .locator('.library-row')
    .filter({ has: page.getByText(label, { exact: true }) })
    .locator('.library-more')
  if (!(await details.evaluate((node) => (node as HTMLDetailsElement).open)))
    await details.locator('summary').click()
}

// Published agents live in the sidebar under Agents -> Published.
export async function openMadeInLab(page: Page) {
  await openSection(page, 'Agents')
  await buildNav(page)
    .getByRole('button', { name: /^Published\s*\d*$/ })
    .click()
}

// Follows an in-app link the way a click on a saved link would.
export const followLink = (page: Page, hash: string) =>
  page.evaluate((link) => {
    window.location.hash = link
  }, hash)

export async function openPerformance(page: Page) {
  await openSection(page, 'Troubleshoot')
  await workspaceNav(page)
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
}

export async function openLiveMap(page: Page) {
  await openSection(page, 'Troubleshoot')
  await workspaceNav(page)
    .getByRole('button', { name: /^Live map/ })
    .click()
}

export async function openHistory(page: Page) {
  await openSection(page, 'Chat')
  await tryNav(page)
    .getByRole('button', { name: /^(Shared history|Recent chats)\s*\d*$/ })
    .click()
}

export const openSharedHistory = openHistory

export async function openRequestLog(page: Page) {
  await openSection(page, 'Developer tools')
  await workspaceNav(page)
    .getByRole('button', { name: /^Request log/ })
    .click()
}

export const openExperiments = (page: Page) =>
  openBenchmarkPage(page, 'Results')

// The Run step shows a summary of what Configure set up; changes happen in Configure.
export async function editConfiguration(page: Page) {
  await page.getByRole('link', { name: 'Edit configuration' }).click()
  await expect(page).toHaveURL(/#benchmarks\/configure$/)
}

export async function continueToRun(page: Page) {
  await page.getByRole('button', { name: 'Continue to Run' }).click()
  await expect(page).toHaveURL(/#benchmarks\/run$/)
}

// The Run step's "What will run" summary.
export const runSummary = (page: Page) =>
  page.getByRole('region', { name: 'What will run' })
