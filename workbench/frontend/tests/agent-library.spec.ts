import { expect, test } from '@playwright/test'
import { guidedReview, screenshot } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { mockEvaluate, openStatus } from './helpers/evaluate-api'
import {
  followLink,
  openAgentLibrary,
  openEvaluate,
  primaryNavItems,
  revealAgentActions,
  waitForLab,
  workspaceNav,
} from './helpers/navigation'
import { expectFitsViewport } from './helpers/layout'

test('browsing root, library, disabled Evaluate and voice keeps settings unchanged and starts nothing', async ({
  page,
}, testInfo) => {
  const writes: string[] = []
  const sockets: string[] = []
  page.on('request', (request) => {
    if (
      new URL(request.url()).pathname.startsWith('/api/') &&
      request.method() !== 'GET'
    )
      writes.push(`${request.method()} ${request.url()}`)
  })
  page.on('websocket', (socket) => sockets.push(socket.url()))
  const state = await openWorkspace(page)
  await mockEvaluate(page, { status: { ...openStatus, enabled: false } })
  const settings = await page.evaluate(() =>
    JSON.stringify({ ...localStorage }),
  )
  await page.goto('/')
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeVisible()
  await expectFitsViewport(page)
  await screenshot(page, testInfo, 'chat-root.png')
  await openAgentLibrary(page)
  await expectFitsViewport(page)
  await screenshot(page, testInfo, 'library-actions.png')
  await openEvaluate(page)
  await expect(page.locator('.eval-availability')).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Start evaluation' }),
  ).toBeDisabled()
  await expectFitsViewport(page)
  await screenshot(page, testInfo, 'evaluate-disabled.png')
  await followLink(page, '#voice')
  await expect(page.locator('.voice-agent-strip')).toHaveAttribute(
    'aria-busy',
    'false',
  )
  await expect(page.getByTestId('voice-availability-badge')).toHaveText(
    'Practice mode',
  )
  await expect(
    page.getByRole('button', { name: 'Start live mic call' }),
  ).toBeDisabled()
  await expectFitsViewport(page)
  await screenshot(page, testInfo, 'voice-simulated.png')
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage }))).toBe(
    settings,
  )
  expect(writes).toEqual([])
  expect(sockets).toEqual([])
  expect(state.requests).toEqual([])
})

test('the Lab opens on Chat and preserves explicit Evaluate and legacy Start links', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  await page.goto('/')
  await waitForLab(page)
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeVisible()
  await expect(primaryNavItems(page)).toContainText([
    'Chat',
    'Evaluate',
    'Agent library',
    'Troubleshoot',
  ])
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Chat', exact: true }),
  ).toHaveAttribute('aria-current', 'page')
  for (const hash of ['#evaluate', '#start']) {
    await page.goto('/' + hash)
    await expect(
      page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
    ).toBeVisible()
  }
})

test('each Evaluate tab has a matching page title', async ({ page }) => {
  await openWorkspace(page)
  await followLink(page, '#experiments')
  const tabs = page.getByRole('navigation', { name: 'Evaluate' })
  for (const [hash, name] of [
    ['experiments', 'Experiments'],
    ['trends', 'Trends'],
    ['performance', 'Performance & pricing'],
    ['evaluate', 'Evaluate an agent'],
  ]) {
    const tab = tabs.getByRole('button', { name, exact: true })
    await tab.click()
    await expect(page).toHaveURL(new RegExp(`#${hash}$`))
    await expect(tab).toHaveAttribute('aria-current', 'page')
    await expect(
      page.getByRole('heading', { level: 1, name, exact: true }),
    ).toBeVisible()
  }
})

test('the Agent library lists each agent as a catalog row, with Evaluate on every agent but Auto-Route', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  await openAgentLibrary(page)
  await expect(page).toHaveURL(/#library$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Agent library' }),
  ).toBeVisible()
  await expect(
    page.getByText('Chat with an agent, or evaluate how well it performs.'),
  ).toBeVisible()
  const list = page.getByRole('list', { name: 'Agents' })
  const row = list.getByRole('listitem').filter({ hasText: guidedReview.label })
  await expect(row).toBeVisible()
  await expect(row.locator('.library-kind')).toContainText(
    /Hosted agent|Prompt agent/,
  )
  await expect(
    row.getByRole('button', { name: `Evaluate ${guidedReview.label}` }),
  ).toBeHidden()
  await expect(row.locator('.library-status')).toHaveText('Available to try')
  await revealAgentActions(page, guidedReview.label)
  await expect(
    row.getByRole('button', { name: `Evaluate ${guidedReview.label}` }),
  ).toBeVisible()
  const autoRoute = list.getByRole('listitem').filter({ hasText: 'Auto-Route' })
  await expect(
    autoRoute.getByRole('button', { name: /^Evaluate / }),
  ).toHaveCount(0)

  await row.getByRole('button', { name: /^Chat with / }).click()
  await expect(page).toHaveURL(/#chat$/)
  await expect(page.locator('.agent-picker')).toContainText(guidedReview.label)
  expect(state.requests).toEqual([])
})

test('the Evaluate action opens the guided Evaluate screen with that agent chosen', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  await openAgentLibrary(page)
  await revealAgentActions(page, guidedReview.label)
  await page
    .getByRole('list', { name: 'Agents' })
    .getByRole('button', { name: `Evaluate ${guidedReview.label}` })
    .click()
  await expect(page).toHaveURL(/#evaluate$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
  ).toBeFocused()
  await expect(page.getByLabel('Agent', { exact: true })).toHaveValue(
    guidedReview.id,
  )
})
