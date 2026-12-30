import { expect, type Page } from '@playwright/test'

export const workspaceNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Workspace' })

const navGroup = (page: Page, name: string) =>
  workspaceNav(page).getByRole('group', { name, exact: true })

// The Chat group: Conversation and Voice Live.
export const tryNav = (page: Page) => navGroup(page, 'Chat')

// The Agents group: browse, create and published agents.
export const buildNav = (page: Page) => navGroup(page, 'Agents')

export const benchmarkNav = (page: Page) => navGroup(page, 'Benchmarks')

export const benchmarkPage = (
  page: Page,
  name: 'Overview' | 'Results' | 'Compare' | 'Trends',
) => benchmarkNav(page).getByRole('button', { name, exact: true })

export const hoodSwitch = (page: Page) =>
  page.getByRole('switch', { name: /Developer tools/ })

export const primaryNavItems = (page: Page) =>
  workspaceNav(page).locator(
    '.nav-chat-row > button:first-child, .nav-section:not(.nav-quiet) > button',
  )

export const waitForLab = (page: Page) =>
  expect(page.locator('.chat-topbar')).toBeVisible()

export const openBenchmarks = (page: Page) =>
  benchmarkPage(page, 'Overview').click()

export const newBenchmark = (page: Page) =>
  page
    .locator('#workspace-sidebar')
    .getByRole('button', { name: 'New benchmark', exact: true })

// Numbered steps, shown only while setting up a new benchmark.
export const setupSteps = (page: Page) =>
  page.getByRole('navigation', { name: 'New benchmark steps' })

export async function openSetupStep(
  page: Page,
  name: 'Connect' | 'Configure' | 'Run',
) {
  if (!(await setupSteps(page).isVisible())) await newBenchmark(page).click()
  await setupSteps(page).getByRole('link', { name, exact: true }).click()
}

export const openEvaluate = (page: Page) => openSetupStep(page, 'Run')

export const openAgentLibrary = (page: Page) =>
  workspaceNav(page)
    .getByRole('button', { name: 'Browse agents', exact: true })
    .click()

// Returns to the chat page the way a saved link would, keeping the conversation.
export const openChat = (page: Page) => followLink(page, '#chat')

// "New agent" opens the plain-English designer, or the template page without one.
export async function openBuild(page: Page) {
  await openAgentLibrary(page)
  await page.getByRole('button', { name: 'New agent', exact: true }).click()
}

// The empty chat's two quiet entry points: sample agents and agent import.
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
  await page
    .getByRole('button', { name: `Try an example with ${label}`, exact: true })
    .click()
}

export async function revealAgentActions(page: Page, label: string) {
  const details = page
    .locator('.library-row')
    .filter({ hasText: label })
    .locator('.library-more')
  if (!(await details.evaluate((node) => (node as HTMLDetailsElement).open)))
    await details.locator('summary').click()
}

// Published agents live in the sidebar under Agents -> "Published agents".
export const openMadeInLab = (page: Page) =>
  buildNav(page)
    .getByRole('button', { name: /^Published agents/ })
    .click()

// Follows an in-app link the way a click on a saved link would.
export const followLink = (page: Page, hash: string) =>
  page.evaluate((link) => {
    window.location.hash = link
  }, hash)

export const openPerformance = (page: Page) =>
  workspaceNav(page)
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()

export const openExperiments = (page: Page) =>
  benchmarkPage(page, 'Results').click()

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
