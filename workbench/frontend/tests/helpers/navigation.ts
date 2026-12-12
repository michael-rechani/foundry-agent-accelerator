import { expect, type Page } from '@playwright/test'

export const workspaceNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Workspace' })

export const tryNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Try an agent' })

export const buildNav = (page: Page) =>
  page.getByRole('navigation', { name: 'Build your own' })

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

// Published agents live under "Build your own" -> "Published".
export async function openMadeInLab(page: Page) {
  await openBuild(page)
  await buildNav(page)
    .getByRole('button', { name: /^Published/ })
    .click()
}

// Follows an in-app link the way a click on a saved link would.
export const followLink = (page: Page, hash: string) =>
  page.evaluate((link) => {
    window.location.hash = link
  }, hash)
