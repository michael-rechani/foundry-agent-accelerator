import { expect, test } from '@playwright/test'
import { guidedReview } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import {
  followLink,
  openAgentLibrary,
  waitForLab,
  workspaceNav,
} from './helpers/navigation'

test('the Lab opens on Evaluate, with Evaluate, Agent library and Troubleshoot in the sidebar', async ({
  page,
}) => {
  await openWorkspace(page)
  await page.goto('/')
  await waitForLab(page)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
  await expect(workspaceNav(page).getByRole('button')).toContainText([
    'Evaluate',
    'Agent library',
    'Troubleshoot',
  ])
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Evaluate', exact: true }),
  ).toHaveAttribute('aria-current', 'page')
  await page.goto('/#start')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
})

test('Evaluate has Experiments and Performance & pricing tabs', async ({
  page,
}) => {
  await openWorkspace(page)
  await followLink(page, '#experiments')
  const tabs = page.getByRole('navigation', { name: 'Evaluate' })
  await expect(
    tabs.getByRole('button', { name: 'Experiments' }),
  ).toHaveAttribute('aria-current', 'page')
  await tabs.getByRole('button', { name: 'Performance & pricing' }).click()
  await expect(page).toHaveURL(/#performance$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Performance & pricing' }),
  ).toBeVisible()
})

test('the Agent library lists each agent with Chat and Evaluate actions', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  await openAgentLibrary(page)
  await expect(page).toHaveURL(/#library$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Agent library' }),
  ).toBeVisible()
  const row = page
    .getByRole('list', { name: 'Agents' })
    .getByRole('listitem')
    .filter({ hasText: guidedReview.label })
  await expect(row).toBeVisible()
  await expect(row.getByRole('button', { name: /^Evaluate / })).toBeVisible()

  await row.getByRole('button', { name: /^Chat with / }).click()
  await expect(page).toHaveURL(/#chat$/)
  await expect(page.locator('.agent-picker')).toContainText(guidedReview.label)
  expect(state.requests).toEqual([])

  await openAgentLibrary(page)
  await page
    .getByRole('list', { name: 'Agents' })
    .getByRole('button', { name: /^Evaluate / })
    .first()
    .click()
  await expect(page).toHaveURL(/#experiments$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
})
