import { expect, test } from '@playwright/test'
import { guidedReview, registry, screenshot } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { mockEvaluate, openStatus } from './helpers/evaluate-api'
import {
  benchmarkPage,
  followLink,
  landingActions,
  newBenchmark,
  openAgentLibrary,
  openBenchmarks,
  openEvaluate,
  openSection,
  primaryNavItems,
  revealAgentActions,
  setupSteps,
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
  await page.goto('/#chat')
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
    page.getByRole('button', { name: 'Live mic unavailable' }),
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

test('Browse resumes the active chat without replacing a draft', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  await page.goto('/#chat')
  const composer = page.getByRole('textbox', { name: 'Message', exact: true })
  await composer.fill('Keep my question')
  await openAgentLibrary(page)
  await page.getByRole('button', { name: /^Continue chat with / }).click()
  await expect(composer).toHaveValue('Keep my question')
  await expect(composer).toBeFocused()
  expect(state.requests).toEqual([])
})

test('the Lab opens on Chat and keeps explicit benchmark links', async ({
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
    'Conversation',
    'Voice Live',
  ])
  await expect(newBenchmark(page)).toHaveCount(0)
  await expect(
    workspaceNav(page).locator('button.nav-section-label'),
  ).toContainText(['Chat', 'Agents', 'Benchmarks', 'Troubleshoot'])
  await openBenchmarks(page)
  await expect(page).toHaveURL(/#benchmarks$/)
  await expect(primaryNavItems(page)).toContainText([
    'Overview',
    'New benchmark',
    'Results',
  ])
  await expect(benchmarkPage(page, 'Overview')).toHaveAttribute(
    'aria-current',
    'page',
  )
  for (const hash of ['#evaluate', '#start']) {
    await page.goto('/' + hash)
    await expect(page).toHaveURL(/#benchmarks\/run$/)
    await expect(
      page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
    ).toBeVisible()
  }
})

test('existing measurement screens are reachable from the sidebar and setup steps', async ({
  page,
}) => {
  await openWorkspace(page)
  await followLink(page, '#experiments')
  for (const [hash, entry, name] of [
    ['results', benchmarkPage(page, 'Results'), 'Results'],
    ['history', benchmarkPage(page, 'Trends'), 'Trends'],
    [
      'pricing',
      workspaceNav(page).getByRole('button', {
        name: 'Performance & pricing',
        exact: true,
      }),
      'Performance & pricing',
    ],
  ] as const) {
    if (hash === 'pricing') await openSection(page, 'Troubleshoot')
    await entry.click()
    await expect(page).toHaveURL(new RegExp(`#benchmarks/${hash}$`))
    await expect(entry).toHaveAttribute('aria-current', 'page')
    await expect(
      page.getByRole('heading', { level: 1, name, exact: true }),
    ).toBeVisible()
    await expect(setupSteps(page)).toHaveCount(0)
  }
  await openEvaluate(page)
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await expect(newBenchmark(page)).toHaveAttribute('aria-current', 'page')
  await expect(
    setupSteps(page).getByRole('link', { name: 'Run', exact: true }),
  ).toHaveAttribute('aria-current', 'step')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
  ).toBeVisible()
})

test('Browse offers Chat and Customize directly and keeps examples and Evaluate under More', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    startup: true,
    config: {
      agents: registry,
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
      },
      auto_route: {
        enabled: true,
        id: 'auto',
        label: 'Auto-route',
        targets: ['finance-contract-control', 'document-intake'],
      },
    },
  })
  await landingActions(page)
    .getByRole('button', { name: 'Choose agent', exact: true })
    .click()
  await expect(page).toHaveURL(/#library$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Browse agents' }),
  ).toBeVisible()
  const list = page.getByRole('list', { name: 'Agents' })
  const row = list
    .getByRole('listitem')
    .filter({ has: page.getByText(guidedReview.label, { exact: true }) })
  await expect(row).toBeVisible()
  await expect(row.locator('.library-kind')).toContainText(
    /Hosted agent|Prompt agent/,
  )
  await expect(row.locator('.library-actions > button:visible')).toHaveText([
    'Chat',
    'Customize',
  ])
  await expect(row.locator('.try-card-action-primary')).toHaveText('Chat')
  const example = row.getByRole('button', {
    name: `Load example prompt for ${guidedReview.label}`,
  })
  await expect(example).toBeHidden()
  await expect(
    row.getByRole('button', { name: `Evaluate ${guidedReview.label}` }),
  ).toBeHidden()
  await expect(row.locator('.library-status')).toHaveText('Available to try')
  await revealAgentActions(page, guidedReview.label)
  await expect(example).toBeVisible()
  await expect(
    row.getByRole('button', { name: `Evaluate ${guidedReview.label}` }),
  ).toBeVisible()
  const autoRoute = list
    .getByRole('listitem')
    .filter({ has: page.getByText('Auto-Route', { exact: true }) })
  await expect(autoRoute).toContainText('Let the Lab choose')
  await expect(
    autoRoute.getByRole('button', { name: /chat with Auto-Route/i }),
  ).toBeVisible()
  await expect(
    autoRoute.locator('.library-more, .try-card-action-remix'),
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
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
  ).toBeFocused()
  await expect(
    page.getByRole('region', { name: 'What will run' }),
  ).toContainText(guidedReview.label)
})
