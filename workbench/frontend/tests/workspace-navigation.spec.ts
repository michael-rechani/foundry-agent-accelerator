import { expect, test } from '@playwright/test'
import { openCreation } from './helpers/creation-lab'
import { openLibrary } from './helpers/library-lab'
import {
  buildNav,
  followLink,
  openBuild,
  openChat,
  openSection,
  tryNav,
  workspaceNav,
} from './helpers/navigation'

test('trace bookmarks keep Back working, and hidden pages keep focus and highlight right', async ({
  page,
}) => {
  await openCreation(page)
  await followLink(page, '#troubleshoot?trace=req-42')
  await expect(page).toHaveURL(/#architecture\?trace=req-42$/)
  await workspaceNav(page)
    .getByRole('button', { name: 'Architecture', exact: true })
    .press('Enter')
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Azure Infrastructure & Traffic Flow',
    }),
  ).toBeFocused()
  await page.goBack()
  await expect(page).toHaveURL(/#architecture\?trace=req-42$/)
  await page.goBack()
  await expect(page).not.toHaveURL(/#architecture/)

  await followLink(page, '#build')
  await expect(
    buildNav(page).getByRole('button', { name: 'Browse', exact: true }),
  ).toHaveAttribute('aria-current', 'page')
})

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
    buildNav(page).getByRole('button', {
      name: 'Quick start',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(page).toHaveTitle(/^Quick start · Agents · /)
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Agents\s*Quick start/)
  await openSection(page, 'Troubleshoot')
  const liveMap = workspaceNav(page).getByRole('button', { name: /^Live map/ })
  await liveMap.click()
  await expect(page).toHaveURL(/#architecture$/)
  await expect(liveMap).toHaveAttribute('aria-current', 'page')
  await workspaceNav(page)
    .getByRole('button', { name: 'Architecture', exact: true })
    .click()
  await expect(page).toHaveURL(/#infrastructure$/)
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Azure Infrastructure & Traffic Flow',
    }),
  ).toBeVisible()
  await page.evaluate(() => {
    window.location.hash = ''
  })
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeVisible()
})

test('Design keeps its sidebar name in the breadcrumb and title', async ({
  page,
}) => {
  await openLibrary(page, { hash: '#library', libraryPreview: true })
  await buildNav(page)
    .getByRole('button', { name: 'Design', exact: true })
    .click()
  await expect(page).toHaveURL(/#build$/)
  await expect(page).toHaveTitle(/^Design · Agents · /)
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Agents\s*Design/)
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
    page.getByRole('button', { name: 'Prepare draft', exact: true }),
  ).toBeVisible()
  expect(state.templateLoads).toBe(2)
  await openChat(page)
  await followLink(page, '#create')
  await expect(
    page.getByRole('button', { name: 'Prepare draft', exact: true }),
  ).toBeVisible()
  expect(state.templateLoads).toBe(2)
})

test('retired hashes gracefully fall back to Chat', async ({ page }) => {
  await openLibrary(page, { hash: '#chat' })
  for (const retired of [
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
        name: 'Conversation',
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
      name: 'Conversation',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
})

test('shared history loads when opened by a direct link', async ({ page }) => {
  await openCreation(page, { hash: '#history' })
  await expect(
    tryNav(page).getByRole('button', { name: /^Shared history/ }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Chat\s*Shared history/)
  await expect(
    page.getByRole('heading', { name: 'Saved conversations', exact: true }),
  ).toBeVisible()
  await expect(
    page.getByText('No saved conversations', { exact: false }),
  ).toBeVisible()
})
