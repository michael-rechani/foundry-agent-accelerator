import { expect, test } from '@playwright/test'
import { openCreation } from './helpers/creation-lab'
import { openLibrary } from './helpers/library-lab'
import {
  buildNav,
  followLink,
  openBuild,
  openChat,
  workspaceNav,
} from './helpers/navigation'

test('workspace pages update their links and support reload and Back/Forward', async ({
  page,
}) => {
  await openLibrary(page, { hash: '#chat' })
  await openBuild(page)
  await expect(page).toHaveURL(/#create$/)
  await buildNav(page)
    .getByRole('button', { name: /^Published/ })
    .click()
  await expect(page).toHaveURL(/#created$/)
  await openChat(page)
  await expect(page).toHaveURL(/#chat$/)
  await page.goBack()
  await expect(page).toHaveURL(/#created$/)
  await expect(
    buildNav(page).getByRole('button', { name: /^Published/ }),
  ).toHaveAttribute('aria-current', 'page')
  await page.goForward()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeVisible()
  await openBuild(page)
  await page.reload()
  await expect(page).toHaveURL(/#create$/)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Agent library',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await workspaceNav(page)
    .getByRole('button', { name: /^Troubleshoot/ })
    .click()
  await expect(page).toHaveURL(/#architecture$/)
  await expect(
    workspaceNav(page).getByRole('button', { name: /^Troubleshoot/ }),
  ).toHaveAttribute('aria-current', 'page')
  await page.evaluate(() => {
    window.location.hash = ''
  })
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeVisible()
})

test('creation keeps one shared catalog load, including after a retry', async ({
  page,
}) => {
  const state = await openCreation(page, {
    hash: '#chat',
    designerAnswer: 'Tell me the job you want the agent to do.',
    templateFailure: true,
  })
  await followLink(page, '#create')
  await expect(page.getByRole('alert')).toContainText(
    'Created-agent storage is unavailable',
  )
  expect(state.templateLoads).toBe(1)
  state.templateFailure = false
  await page
    .getByRole('button', { name: 'Retry templates', exact: true })
    .click()
  await expect(
    page.getByRole('button', { name: 'Review setup', exact: true }),
  ).toBeVisible()
  expect(state.templateLoads).toBe(2)
  await openChat(page)
  await followLink(page, '#create')
  await expect(
    page.getByRole('button', { name: 'Review setup', exact: true }),
  ).toBeVisible()
  expect(state.templateLoads).toBe(2)
})

test('empty and retired hashes gracefully fall back to Chat', async ({
  page,
}) => {
  await openLibrary(page, { hash: '#chat' })
  for (const retired of [
    '#',
    '#unknown',
    '#demos',
    '#agents',
    '#reviews',
    '#projects',
    '#addons',
    '#review-12345678-1234-1234-1234-123456789abc',
  ]) {
    await followLink(page, retired)
    await expect(
      workspaceNav(page).getByRole('button', {
        name: 'Chat',
        exact: true,
      }),
    ).toHaveAttribute('aria-current', 'page')
    await expect(
      page.getByRole('textbox', { name: 'Message', exact: true }),
    ).toBeVisible()
  }
})

test('a Lab without creation replaces an unavailable creation link', async ({
  page,
}) => {
  await openLibrary(page, { hash: '#create', withoutCreation: true })
  await expect(page).toHaveURL(/#chat$/)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Chat',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
})

test('shared history loads when opened by a direct link', async ({ page }) => {
  await openCreation(page, { hash: '#history' })
  await expect(
    page.getByRole('heading', { name: 'Saved conversations', exact: true }),
  ).toBeVisible()
  await expect(
    page.getByText('No saved conversations', { exact: false }),
  ).toBeVisible()
})
