import { expect, test } from '@playwright/test'
import { screenshot } from './fixtures'
import {
  healthy,
  labStatus,
  openDetails,
  openOverview,
  openWorkspace,
  serviceStatus,
} from './helpers/chat-lab'
import { workspaceNav } from './helpers/navigation'

test('Operations Overview shows service health, when it was checked and re-checks on request', async ({
  page,
}, testInfo) => {
  await page.clock.install()
  const state = await openWorkspace(page)
  const nav = workspaceNav(page)
  expect(state.healthRequests).toBe(0)
  await openOverview(page)
  for (const service of ['Lab', 'Foundry connection', 'History store'])
    await expect(serviceStatus(page, service)).toHaveText('Ready')
  await expect(labStatus(page)).toHaveText('Ready')
  await expect(page.locator('.operations-actions .micro-label')).toHaveText(
    /^Status as of \d{1,2}:\d{2}/,
  )
  await expect(page.getByText('Auto-refreshes every minute.')).toBeVisible()
  await screenshot(page, testInfo, 'operations-overview.png')
  expect(state.healthRequests).toBe(1)

  // Coming back inside the minute re-uses the last answer.
  await nav
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  await openOverview(page)
  await expect(serviceStatus(page, 'Foundry connection')).toHaveText('Ready')

  const refresh = page.getByRole('button', { name: 'Refresh', exact: true })
  await refresh.click()
  await expect.poll(() => state.healthRequests).toBe(2)
  expect(state.healthUrls[0]).not.toContain('refresh=1')
  expect(state.healthUrls[1]).toContain('refresh=1')
  await expect(refresh).toBeEnabled()
  expect(state.healthRequests).toBe(2)

  // Opening it again after a minute asks again.
  await page.clock.runFor(61_000)
  await nav
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  await openOverview(page)
  await expect.poll(() => state.healthRequests).toBe(3)
})

test('Operations Overview shows MCP tool plane row, probe latencies, and per-agent Foundry breakdown', async ({
  page,
}) => {
  await openWorkspace(page, {
    health: {
      status: 200,
      body: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        checked_at: '2026-04-20T12:00:00Z',
        probed_live: true,
        foundry_detail: {
          elapsed_ms: 192,
          token_ms: 24,
          read_ms: 168,
          agents: [
            {
              id: 'customer-support-escalation',
              agent: 'customer-support-escalation-agent',
              kind: 'hosted',
              status: 'ready',
              elapsed_ms: 168,
            },
          ],
        },
        cosmos_detail: { elapsed_ms: 29 },
        mcp_detail: {
          elapsed_ms: 12,
          tool_count: 10,
          knowledge_mode: 'bundled',
          search_status: 'disabled',
        },
      },
    },
  })
  await openOverview(page)
  await expect(serviceStatus(page, 'MCP tool plane')).toHaveText('Ready')
  await expect(page.locator('.operations-services')).toContainText('10 tools')
  await expect(page.locator('.operations-services')).toContainText('192ms')
  await expect(page.locator('.operations-services')).toContainText(
    'customer-support-escalation-agent',
  )
})

for (const item of [
  {
    name: 'a service needs attention',
    options: {
      health: {
        status: 503,
        body: { status: 'degraded', foundry: 'unavailable', cosmos: 'ready' },
      },
    },
    overall: 'Needs attention',
    foundry: 'Needs attention',
    history: 'Ready',
  },
  {
    name: 'the Lab is still starting',
    options: { health: { status: 503, body: { status: 'starting' } } },
    overall: 'Starting',
    foundry: 'Starting',
    history: 'Starting',
  },
  {
    name: 'a preview has no live connections',
    options: {
      preview: true,
      health: { status: 503, body: { status: 'disabled' } },
    },
    overall: 'Preview only',
    foundry: 'Off',
    history: 'Off',
  },
  {
    name: 'the answer cannot be read',
    options: { health: { status: 502, html: true } },
    overall: "Couldn't check",
    foundry: "Couldn't check",
    history: "Couldn't check",
  },
] satisfies {
  name: string
  options: Parameters<typeof openWorkspace>[1]
  overall: string
  foundry: string
  history: string
}[])
  test(`Operations Overview says so when ${item.name}`, async ({ page }) => {
    await openWorkspace(page, item.options)
    await openOverview(page)
    await expect(labStatus(page)).toHaveText(item.overall)
    await expect(serviceStatus(page, 'Lab')).toHaveText('Ready')
    await expect(serviceStatus(page, 'Foundry connection')).toHaveText(
      item.foundry,
    )
    await expect(serviceStatus(page, 'History store')).toHaveText(item.history)
  })

test('Refresh on Operations Overview recovers after a failed check', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    health: [{ status: 502, html: true }, healthy],
  })
  await openOverview(page)
  await expect(serviceStatus(page, 'Foundry connection')).toHaveText(
    "Couldn't check",
  )
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(serviceStatus(page, 'Foundry connection')).toHaveText('Ready')
  await expect(labStatus(page)).toHaveText('Ready')
  expect(state.healthRequests).toBe(2)
})

test('preview calls do not count as live performance', async ({ page }) => {
  await openWorkspace(page, { preview: true })
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Synthetic preview request')
  // Local preview has no Send, so nothing can reach the model.
  await expect(page.getByRole('button', { name: 'Send message' })).toHaveCount(
    0,
  )
  await page.getByRole('button', { name: 'Copy prompt' }).click()
  await page
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  await expect(page.locator('.metric-strip > div').first()).toContainText('0')
})

test('replies show reported tokens and Performance estimates cost from user rates', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    usage: {
      input_tokens: 1200,
      output_tokens: 300,
      total_tokens: 1500,
      cached_tokens: 200,
      reasoning_tokens: 120,
    },
  })
  await page.evaluate(() => localStorage.removeItem('foundry-lab-token-rates'))
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Review the fictional application')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-heading')).toContainText(
    '1.0s · 1,500 tokens',
  )
  await openDetails(page)
  await page.locator('.receipt-details > summary').click()
  await expect(page.locator('.usage-detail')).toContainText(
    '1,200 in (200 cached) · 300 out (120 reasoning) · 1,500 total',
  )
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect.poll(() => state.saves.length).toBe(1)
  expect(state.saves[0].turns[0].result.usage?.total_tokens).toBe(1500)

  const nav = workspaceNav(page)
  await nav.getByRole('button', { name: /^Request log/ }).click()
  await expect(
    page.getByRole('table', { name: 'Request log' }).locator('tbody td').nth(4),
  ).toHaveText('1,500 tokens')
  await nav
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  const cost = page.getByRole('region', { name: 'Token usage and cost' })
  await expect(cost.locator('.metric-strip > div')).toHaveText([
    /Input tokens\s*1,200/,
    /Output tokens\s*300/,
    /Estimated cost\s*Add your rates/,
  ])
  await cost.getByLabel('Input rate per 1M tokens', { exact: true }).fill('2')
  await cost.getByLabel('Output rate per 1M tokens').fill('8')
  await cost.getByRole('button', { name: 'Use rates' }).click()
  await expect(cost).toContainText(
    'Uses your rates (in your currency) across all models',
  )
  await expect(cost).toContainText(
    "failed, stopped, or timed-out calls aren't counted",
  )
  // 1,200 x 2 / 1M + 300 x 8 / 1M
  await expect(cost.locator('.metric-strip > div').nth(2)).toContainText(
    '0.0048',
  )
  await openOverview(page)
  await expect(page.locator('.metric-strip-4 > div').last()).toContainText(
    'Estimated at your rates for all models',
  )
  await page.reload()
  await nav
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  await expect(
    cost.getByLabel('Input rate per 1M tokens', { exact: true }),
  ).toHaveValue('2')
  await cost.getByRole('button', { name: 'Clear' }).click()
  expect(
    await page.evaluate(() => localStorage.getItem('foundry-lab-token-rates')),
  ).toBeNull()
  await expect(cost.locator('#budget-alert-status')).toContainText(
    'budget alerts aren’t set up for this Lab',
  )
})

test('Performance says when an Azure budget alerts on Lab spend', async ({
  page,
}) => {
  await openWorkspace(page, { config: { budget_alerts: true } })
  await workspaceNav(page)
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  const status = page.locator('#budget-alert-status')
  await expect(status).toContainText('50%, 80% and 100%')
  await expect(status).not.toContainText('aren’t set up')
})

test('small positive cost estimates never appear as zero', async ({ page }) => {
  await openWorkspace(page, {
    usage: {
      input_tokens: 10,
      output_tokens: 10,
      total_tokens: 20,
      cached_tokens: 0,
      reasoning_tokens: 0,
    },
  })
  await page.evaluate(() => localStorage.removeItem('foundry-lab-token-rates'))
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Hello')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-heading')).toContainText('20 tokens')
  const nav = workspaceNav(page)
  await nav
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  const cost = page.getByRole('region', { name: 'Token usage and cost' })
  await cost.getByLabel('Input rate per 1M tokens', { exact: true }).fill('0.4')
  await cost.getByLabel('Output rate per 1M tokens').fill('1.6')
  await cost.getByRole('button', { name: 'Use rates' }).click()
  await expect(cost.locator('.metric-strip > div').nth(2)).toContainText(
    '<0.0001',
  )
  await openOverview(page)
  await expect(page.locator('.metric-strip-4 > div').last()).toContainText(
    'Estimated at your rates for all models: <0.0001',
  )
  await nav
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  await cost.getByLabel('Input rate per 1M tokens', { exact: true }).fill('0')
  await cost.getByLabel('Output rate per 1M tokens').fill('0')
  await cost.getByRole('button', { name: 'Use rates' }).click()
  await expect(cost.locator('.metric-strip > div').nth(2)).toHaveText(
    /Estimated cost\s*0$/,
  )
})

test('replies without reported tokens say so instead of showing zero', async ({
  page,
}, testInfo) => {
  await openWorkspace(page, { usage: null })
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Review the fictional application')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-heading')).toContainText(
    'Token total not reported',
  )
  await workspaceNav(page)
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  const cost = page.getByRole('region', { name: 'Token usage and cost' })
  await expect(cost).toContainText('1 didn’t report complete token counts')
  await expect(cost.locator('.metric-strip > div').first()).toContainText(
    'Unavailable',
  )
  await cost.getByLabel('Input rate per 1M tokens', { exact: true }).fill('2')
  await cost.getByLabel('Output rate per 1M tokens').fill('8')
  await cost.getByRole('button', { name: 'Use rates' }).click()
  await expect(cost.locator('.metric-strip > div').nth(2)).toContainText(
    'No complete usage',
  )
  await openOverview(page)
  await expect(page.locator('.metric-strip-4 > div').last()).toContainText(
    'Unavailable',
  )
  await expect(page.locator('.metric-strip-4 > div').last()).toContainText(
    '1 request without complete counts',
  )
  await expect(page.locator('.metric-strip-4 > div').last()).toContainText(
    'No complete token totals to estimate',
  )
  await page.screenshot({
    path: testInfo.outputPath('incomplete-usage-overview.png'),
  })
})

test('partial token reports are excluded rather than estimated as free', async ({
  page,
}) => {
  await openWorkspace(page, {
    usage: { input_tokens: 1200, output_tokens: null, total_tokens: 1500 },
  })
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Review the fictional application')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-heading')).toContainText('1,500 tokens')
  await workspaceNav(page)
    .getByRole('button', { name: 'Performance & pricing', exact: true })
    .click()
  const cost = page.getByRole('region', { name: 'Token usage and cost' })
  await expect(cost).toContainText('1 didn’t report complete token counts')
  await expect(cost.locator('.metric-strip > div').first()).toContainText(
    'Unavailable',
  )
  await cost.getByLabel('Input rate per 1M tokens', { exact: true }).fill('2')
  await cost.getByLabel('Output rate per 1M tokens').fill('8')
  await cost.getByRole('button', { name: 'Use rates' }).click()
  await expect(cost.locator('.metric-strip > div').nth(2)).toContainText(
    'No complete usage',
  )
  await openOverview(page)
  await expect(page.locator('.metric-strip-4 > div').last()).toContainText(
    'Unavailable',
  )
})

test('Operations Overview shows amber Slow probe badges and per-stage timings without shifting Request log columns', async ({
  page,
}) => {
  await openWorkspace(page, {
    usage: {
      input_tokens: 1200,
      output_tokens: 300,
      total_tokens: 1500,
      cached_tokens: 0,
      reasoning_tokens: 0,
    },
    elapsedMs: 9400,
    timings: {
      total_ms: 9400,
      triage_ms: 300,
      specialist_ms: 9100,
    },
    health: {
      status: 200,
      body: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        checked_at: '2026-04-20T12:00:00Z',
        probed_live: true,
        foundry_detail: {
          elapsed_ms: 3600,
          token_ms: 45,
          read_ms: 3555,
          agents: [
            {
              id: 'customer-support-escalation',
              agent: 'customer-support-escalation-agent',
              kind: 'hosted',
              status: 'ready',
              elapsed_ms: 2840,
            },
          ],
        },
        cosmos_detail: { elapsed_ms: 610 },
        mcp_detail: {
          elapsed_ms: 380,
          tool_count: 10,
          knowledge_mode: 'bundled',
          search_status: 'disabled',
        },
      },
    },
  })

  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Check SLA')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toBeVisible()

  await openOverview(page)
  await expect(labStatus(page)).toHaveText('Slow')
  await expect(serviceStatus(page, 'Foundry connection')).toHaveText(
    'Slow · 3600ms',
  )
  await expect(serviceStatus(page, 'Foundry connection')).toHaveClass(/slow/)
  await expect(serviceStatus(page, 'History store')).toHaveText('Slow · 610ms')
  await expect(serviceStatus(page, 'MCP tool plane')).toHaveText('Slow · 380ms')
  await expect(page.locator('.operations-agent-chip.slow')).toContainText(
    'Slow · 2840ms',
  )
  await expect(page.locator('.operations-timing-meta')).toHaveText(
    'Triage 0.3s · Specialist 9.1s',
  )

  await workspaceNav(page)
    .getByRole('button', { name: /^Request log/ })
    .click()
  const rowCells = page
    .getByRole('table', { name: 'Request log' })
    .locator('tbody td')
  await expect(rowCells.nth(3)).toContainText('Triage 0.3s · Specialist 9.1s')
  await expect(rowCells.nth(4)).toHaveText('1,500 tokens')
})

test('Topbar shows Sign out link only when Microsoft Entra user is signed in', async ({
  page,
  context,
}) => {
  await openWorkspace(page, {
    config: {
      user: {
        display_name: 'Alex Rivera',
        principal_name: 'alex.rivera@contoso.example',
        principal_id: '11111111-2222-4333-8444-555555555555',
        can_create_agents: true,
        auth_mode: 'entra',
      },
    },
  })
  const signOut = page.getByRole('link', { name: 'Sign out', exact: true })
  await expect(signOut).toBeVisible()
  await expect(signOut).toHaveAttribute(
    'href',
    '/.auth/logout?post_logout_redirect_uri=/',
  )

  const previewPage = await context.newPage()
  await openWorkspace(previewPage, { preview: true })
  await expect(
    previewPage.getByRole('link', { name: 'Sign out', exact: true }),
  ).toHaveCount(0)
  await previewPage.close()
})

test('Local preview Operations Overview skips background 503 health fetches while keeping Refresh live', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    preview: true,
    health: { status: 503, body: { status: 'disabled' } },
  })
  await openOverview(page)
  await expect(labStatus(page)).toHaveText('Preview only')
  await expect(serviceStatus(page, 'Foundry connection')).toHaveText('Off')
  await expect(serviceStatus(page, 'History store')).toHaveText('Off')
  expect(state.healthRequests).toBe(0)

  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect.poll(() => state.healthRequests).toBe(1)
  expect(state.healthUrls[0]).toContain('refresh=1')
})
