import { expect, type Page } from '@playwright/test'

export const workspaceNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Workspace' })

export const libraryNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Agents' })

export const hoodSwitch = (page: Page) =>
  page.getByRole('switch', { name: /Developer tools/ })

export const waitForLab = (page: Page) =>
  expect(workspaceNav(page)).toBeVisible()

export const openChat = (page: Page) =>
  workspaceNav(page).getByRole('button', { name: 'Chat', exact: true }).click()

// The library tabs live under "Agents" in the workspace navigation.
export async function openLibraryTab(page: Page, name: string | RegExp) {
  await workspaceNav(page)
    .getByRole('button', { name: /^Agents/ })
    .click()
  await libraryNav(page).getByRole('button', { name }).click()
}

// The agents made in this Lab have a direct tab inside Agents.
export async function openMadeInLab(page: Page) {
  await openLibraryTab(page, /^Made in this Lab/)
}

// Guided demos are reached directly from the Agents action bar.
export async function openGuidedDemos(page: Page) {
  await openLibraryTab(page, 'Guided demos')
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
