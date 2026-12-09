import { expect, type Page } from '@playwright/test'

export const workspaceNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Workspace' })

export const tryNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Try an agent' })

export const buildNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Build your own' })

export const libraryNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Agents' })

export const hoodSwitch = (page: Page) =>
  page.getByRole('switch', { name: /Developer tools/ })

export const waitForLab = (page: Page) =>
  expect(workspaceNav(page)).toBeVisible()

export const openChat = (page: Page) =>
  workspaceNav(page)
    .getByRole('button', { name: 'Try an agent', exact: true })
    .click()

export const openBuild = (page: Page) =>
  workspaceNav(page)
    .getByRole('button', { name: /^Build your own/ })
    .click()

// Legacy library tabs remain reachable via URL hash links (#library / #agents / #demos).
export async function openLibraryTab(page: Page, name: string | RegExp) {
  await followLink(page, '#library')
  await libraryNav(page).getByRole('button', { name }).click()
}

// Published agents live under "Build your own" -> "Published".
export async function openMadeInLab(page: Page) {
  await openBuild(page)
  await buildNav(page)
    .getByRole('button', { name: /^Published/ })
    .click()
}

// Guided demos remain directly reachable via #demos.
export async function openGuidedDemos(page: Page) {
  await followLink(page, '#demos')
}

// Opens the progressive-disclosure job matcher inside Library.
export async function openJobFinder(page: Page) {
  const toggle = page.getByRole('button', { name: 'Match by job description' })
  if ((await toggle.getAttribute('aria-expanded')) !== 'true') {
    await toggle.click()
  }
  return page.getByRole('region', { name: 'Describe the job' })
}

// Follows an in-app link the way a click on a saved link would.
export const followLink = (page: Page, hash: string) =>
  page.evaluate((link) => {
    window.location.hash = link
  }, hash)
