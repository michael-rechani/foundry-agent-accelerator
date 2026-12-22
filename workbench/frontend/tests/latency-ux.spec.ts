import { expect, test } from '@playwright/test'
import { registry } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'

const autoRoute = {
  enabled: true,
  id: 'auto',
  label: 'Auto-route',
  targets: ['customer-support-escalation', 'finance-contract-control'],
}

const picker = (page: import('@playwright/test').Page) =>
  page.locator('.agent-picker')

function watchWarmRequests(page: import('@playwright/test').Page) {
  const warms: { agent_id: string; thread: string }[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/api/warm')
      warms.push(request.postDataJSON())
  })
  return warms
}

test('the empty chat tells people what a first answer usually takes', async ({
  page,
}) => {
  await openWorkspace(page)
  await expect(page.locator('.welcome-expectation')).toHaveText(
    'Typical reply time: about 14 seconds for the first answer and about 9 seconds for follow-ups. Measured on the deployed Lab in Dec 2026.',
  )
  // The existing data boundary line stays the only element with its class.
  await expect(page.locator('.welcome-data-boundary')).toHaveCount(1)
  await expect(page.locator('.welcome-data-boundary')).toHaveText(
    "Use fictional data; sample agents don't connect to your systems.",
  )
})

test('Auto-route shows its own measured time and the line goes away once the chat starts', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: { agents: registry, auto_route: autoRoute },
    startup: true,
  })
  await expect(picker(page).locator('.agent-name')).toHaveText('Auto-route')
  await expect(page.locator('.welcome-expectation')).toHaveText(
    'Typical reply time: about 18 seconds for the first answer and about 13 seconds for follow-ups. Measured on the deployed Lab in Dec 2026.',
  )
  await expect(page.locator('.welcome-data-boundary')).toHaveText(
    "Use fictional data; sample agents don't connect to your systems.",
  )
  await page.getByRole('textbox', { name: 'Message' }).fill('Check APP-1')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.chat-welcome')).toHaveCount(0)
})

test('an agent nobody measured gets no time estimate', async ({ page }) => {
  const unmeasured = {
    ...registry[0],
    id: 'created-unmeasured',
    label: 'Unmeasured agent',
  }
  await openWorkspace(page, {
    config: { agents: [unmeasured], default_agent: unmeasured.id },
  })
  await expect(page.locator('.chat-welcome')).toBeVisible()
  await expect(page.locator('.welcome-expectation')).toHaveCount(0)
})

test('opening the Lab warms the selected hosted agent once, and sending does not warm again', async ({
  page,
}) => {
  const warms = watchWarmRequests(page)
  await openWorkspace(page, { config: { session_warm: true } })
  await expect.poll(() => warms.length).toBe(1)
  expect(warms[0].agent_id).toBe('customer-support-escalation')
  expect(warms[0].thread).toMatch(/^[0-9a-f-]{36}$/)
  expect(Object.keys(warms[0]).sort()).toEqual(['agent_id', 'thread'])
  await page.getByRole('textbox', { name: 'Message' }).fill('Check APP-1')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.getByText('Section 1 is missing a budget.')).toBeVisible()
  expect(warms).toHaveLength(1)
})

test('Auto-route warms once on open, and prompt agents are never warmed', async ({
  page,
}) => {
  const warms = watchWarmRequests(page)
  await openWorkspace(page, {
    config: { agents: registry, auto_route: autoRoute, session_warm: true },
    startup: true,
  })
  await expect.poll(() => warms.length).toBe(1)
  expect(warms[0].agent_id).toBe('auto')

  await picker(page).click()
  await page
    .getByRole('dialog', { name: 'Choose an agent' })
    .getByRole('button', { name: /Finance & Billing/ })
    .click()
  await expect.poll(() => warms.length).toBe(2)
  expect(warms[1].agent_id).toBe('finance-contract-control')
  expect(warms[1].thread).not.toBe(warms[0].thread)

  await picker(page).click()
  await page
    .getByRole('dialog', { name: 'Choose an agent' })
    .getByRole('button', { name: /Document Assistant/ })
    .click()
  await expect(picker(page).locator('.agent-name')).toHaveText(
    'Document Assistant',
  )
  await page.waitForTimeout(300)
  expect(warms).toHaveLength(2)
})

test('nothing is warmed when the Lab does not report warm-up', async ({
  page,
}) => {
  const warms = watchWarmRequests(page)
  await openWorkspace(page, {
    config: { agents: registry, auto_route: autoRoute },
    startup: true,
  })
  await page.waitForTimeout(300)
  expect(warms).toHaveLength(0)
})
