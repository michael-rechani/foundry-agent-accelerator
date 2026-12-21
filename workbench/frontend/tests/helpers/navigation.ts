import { expect, type Page } from '@playwright/test'

export const workspaceNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Workspace' })

export const tryNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Chat or voice' })

export const buildNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Agent library' })

export const hoodSwitch = (page: Page) =>
  page.getByRole('switch', { name: /Developer tools/ })

// The Chat, Evaluate, Agent library and Troubleshoot items, in sidebar order.
export const primaryNavItems = (page: Page) =>
  workspaceNav(page).locator(
    '.nav-chat-row > button:first-child, .nav-section:first-child > button',
  )

export const waitForLab = (page: Page) =>
  expect(page.locator('.chat-topbar')).toBeVisible()

export const openEvaluate = (page: Page) =>
  workspaceNav(page)
    .getByRole('button', { name: 'Evaluate', exact: true })
    .click()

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

// Loads a library agent's fictional example into a new chat without sending it.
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
  await page
    .getByRole('main')
    .getByRole('button', { name: /^Published/ })
    .click()
}

// Follows an in-app link the way a click on a saved link would.
export const followLink = (page: Page, hash: string) =>
  page.evaluate((link) => {
    window.location.hash = link
  }, hash)

// Performance & pricing is a tab on the Evaluate page.
export async function openPerformance(page: Page) {
  const tabs = page.getByRole('navigation', { name: 'Evaluate' })
  if (!(await tabs.isVisible())) await openEvaluate(page)
  await tabs.getByRole('button', { name: 'Performance & pricing' }).click()
}

export const openExperiments = async (page: Page) => {
  const tabs = page.getByRole('navigation', { name: 'Evaluate' })
  if (!(await tabs.isVisible())) await openEvaluate(page)
  await tabs.getByRole('button', { name: 'Experiments' }).click()
}
