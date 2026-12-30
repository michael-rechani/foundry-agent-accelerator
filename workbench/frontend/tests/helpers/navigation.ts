import { expect, type Page } from '@playwright/test'

export const workspaceNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Workspace' })

export const tryNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Chat or voice' })

export const buildNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Agent library' })

export const hoodSwitch = (page: Page) =>
  page.getByRole('switch', { name: /Developer tools/ })

export const primaryNavItems = (page: Page) =>
  workspaceNav(page).locator(
    '.nav-chat-row > button:first-child, .nav-section:nth-child(-n+2) > button',
  )

export const waitForLab = (page: Page) =>
  expect(page.locator('.chat-topbar')).toBeVisible()

export const benchmarkNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Benchmarks' })

export const openBenchmarks = (page: Page) =>
  workspaceNav(page)
    .getByRole('button', { name: 'Benchmarks', exact: true })
    .click()

export async function openEvaluate(page: Page) {
  if (!(await benchmarkNav(page).isVisible())) await openBenchmarks(page)
  await benchmarkNav(page)
    .getByRole('link', { name: 'Run', exact: true })
    .click()
}

export const openAgentLibrary = (page: Page) =>
  workspaceNav(page)
    .getByRole('button', { name: 'Agent library', exact: true })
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

// Starts a chat with one named agent from the Agent library.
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

// Published agents live in the Agent library -> "Published".
export async function openMadeInLab(page: Page) {
  await openAgentLibrary(page)
  await buildNav(page)
    .getByRole('button', { name: /^Published/ })
    .click()
}

// Follows an in-app link the way a click on a saved link would.
export const followLink = (page: Page, hash: string) =>
  page.evaluate((link) => {
    window.location.hash = link
  }, hash)

export async function openPerformance(page: Page) {
  const nav = benchmarkNav(page)
  if (!(await nav.isVisible())) await openBenchmarks(page)
  await nav.getByRole('link', { name: 'Performance & pricing' }).click()
}

export const openExperiments = async (page: Page) => {
  const nav = benchmarkNav(page)
  if (!(await nav.isVisible())) await openBenchmarks(page)
  await nav.getByRole('link', { name: 'Analyze' }).click()
}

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
