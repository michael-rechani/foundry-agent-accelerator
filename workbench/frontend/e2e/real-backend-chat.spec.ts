import { readFileSync } from 'node:fs'
import {
  type APIRequestContext,
  type Page,
  expect,
  test,
} from '@playwright/test'
import { openAgentLibrary, openSection } from '../tests/helpers/navigation'

// The page runs against the real app in private mode, with no Azure access.
const promptMarker = 'PROMPT-MARKER-4419'
const replyMarker = 'REPLY-MARKER-7731'
const finalMarker = 'to the regional duty manager.'
const supportAgent = 'customer-support-escalation'

async function setAgentEnabled(
  request: APIRequestContext,
  agent: string,
  enabled: boolean,
) {
  const response = await request.put(`/api/agent-availability/${agent}`, {
    headers: { 'X-Workbench-Request': '1' },
    data: { enabled },
  })
  await expect(response).toBeOK()
}

async function sendMessage(page: Page, prompt?: string) {
  const message = page.getByRole('textbox', { name: 'Message' })
  if (prompt !== undefined) await message.fill(prompt)
  await expect(page.getByRole('button', { name: 'Send message' })).toBeEnabled()
  const [reply] = await Promise.all([
    page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === '/api/reviews' &&
        response.request().method() === 'POST',
    ),
    message.press('Enter'),
  ])
  expect(reply.status()).toBe(200)
  expect(reply.headers()['content-type']).toContain('text/event-stream')
}

async function startSpecialistTurn(page: Page, prompt?: string) {
  await sendMessage(page, prompt)
  // The fake model cannot complete until the test explicitly releases it.
  const liveReply = page.getByRole('article', { name: 'Live reply' })
  await expect(liveReply.getByText(replyMarker)).toBeVisible()
  await expect(page.getByText(finalMarker)).toHaveCount(0)
}

async function finishTurn(page: Page) {
  await expect(await page.request.post('/__e2e/finish-turn')).toBeOK()
  await expect(page.getByRole('article', { name: 'Live reply' })).toHaveCount(0)
  await expect(page.getByText(finalMarker)).toBeVisible()
}

async function slotAvailable(request: APIRequestContext) {
  const response = await request.get('/__e2e/review-slot')
  await expect(response).toBeOK()
  return (await response.json()).available === true
}

test('one chat turn streams a reply through the real backend without logging text', async ({
  page,
}) => {
  const failedCalls: string[] = []
  page.on('response', (response) => {
    if (new URL(response.url()).pathname.startsWith('/api/') && !response.ok())
      failedCalls.push(`${response.status()} ${response.url()}`)
  })
  const workspace = page.getByRole('navigation', { name: 'Workspace' })
  const chooser = page.getByRole('dialog', { name: 'Choose an agent' })

  // The fixture's in-memory workspace persists across specs and CI retries.
  await setAgentEnabled(page.request, supportAgent, false)
  await setAgentEnabled(page.request, 'finance-contract-control', false)
  await page.goto('/#chat')
  await expect(
    page.getByRole('heading', { name: 'No agents enabled for Chat' }),
  ).toBeVisible()
  await page
    .getByRole('main')
    .getByRole('button', { name: 'Browse agents', exact: true })
    .click()
  await page
    .getByRole('button', { name: 'Enable Customer Support for Chat' })
    .click()
  await expect(
    page.getByRole('button', { name: 'Disable Customer Support for Chat' }),
  ).toBeVisible()
  await expect(
    page.getByText(/Auto-Route needs at least two enabled agents/),
  ).toBeVisible()
  await page
    .getByRole('button', { name: 'Enable Finance & Billing for Chat' })
    .click()
  const autoRow = page
    .getByRole('list', { name: 'Agents' })
    .getByText('Auto-Route', { exact: true })
  await expect(autoRow).toBeVisible()
  await openSection(page, 'Chat')
  await workspace
    .getByRole('button', { name: 'Conversation', exact: true })
    .click()
  // The untouched chat follows availability as the second specialist is enabled.
  await page.getByRole('button', { name: 'Auto-Route', exact: true }).click()
  await expect(
    chooser.getByRole('button', { name: /^Let the Lab choose|^Auto-route/i }),
  ).toBeVisible()
  await expect(
    chooser.getByRole('button', { name: /^Customer Support/ }),
  ).toBeVisible()
  await expect(
    chooser.getByRole('button', { name: /^Finance & Billing/ }),
  ).toBeVisible()
  await chooser.getByRole('searchbox').press('Escape')
  await openAgentLibrary(page)
  await page
    .getByRole('button', { name: 'Disable Finance & Billing for Chat' })
    .click()
  await expect(autoRow).toHaveCount(0)
  await page.reload()
  await openSection(page, 'Chat')
  await workspace
    .getByRole('button', { name: 'Conversation', exact: true })
    .click()
  const agentPicker = page.getByRole('button', {
    name: 'Customer Support',
    exact: true,
  })
  await agentPicker.click()
  await expect(
    chooser.getByRole('button', { name: /^Finance & Billing/ }),
  ).toHaveCount(0)
  await expect(
    chooser.getByText(/Auto-Route needs at least two enabled agents/),
  ).toBeVisible()
  await chooser.getByRole('searchbox').press('Escape')

  await startSpecialistTurn(
    page,
    `Triage ticket SUP-DEMO-8841. ${promptMarker} asks for a refund.`,
  )
  await finishTurn(page)
  expect(failedCalls).toEqual([])

  const log = readFileSync(process.env.E2E_LOG_FILE ?? '', 'utf8')
  expect(log).toContain('/api/reviews')
  for (const text of [promptMarker, replyMarker, 'SUP-DEMO-8841'])
    expect(log).not.toContain(text)
})

test('Auto-Route replies to a greeting before handing a built-in example to a specialist', async ({
  page,
}) => {
  await setAgentEnabled(page.request, supportAgent, true)
  await setAgentEnabled(page.request, 'finance-contract-control', true)
  try {
    await page.goto('/#chat')
    await expect(
      page.getByRole('button', { name: 'Auto-Route', exact: true }),
    ).toBeEnabled()
    await sendMessage(page, 'Hello')
    const greeting = page.locator('.assistant-message')
    await expect(greeting).toContainText('Hi! What would you like to try?')
    await expect(greeting).toContainText('Customer Support, Finance & Billing')
    await expect(greeting.locator('.routing-pill')).toHaveText(
      'No specialist called',
    )
    await greeting.getByRole('button', { name: 'Built-in examples' }).click()
    await greeting.getByRole('button', { name: 'Customer Support' }).click()
    await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
      /Northwind Logistics/,
    )
    await startSpecialistTurn(page)
    await finishTurn(page)
    await expect(page.locator('.routing-pill').last()).toHaveText(
      'Routed to Customer Support',
    )
    await expect(page.locator('.agent-picker .agent-name')).toHaveText(
      'Auto-Route',
    )
  } finally {
    await setAgentEnabled(page.request, 'finance-contract-control', false)
  }
})

test('Stop clears the live reply and lets the next turn take the only review slot', async ({
  page,
}) => {
  await setAgentEnabled(page.request, supportAgent, true)
  await page.goto('/#chat')

  const prompt = 'Triage this demo refund request.'
  await startSpecialistTurn(page, prompt)
  expect(await slotAvailable(page.request)).toBe(false)

  const stop = page.getByRole('button', { name: 'Stop waiting' })
  await stop.click()
  await expect(page.getByRole('alert')).toContainText('Stopped waiting.')
  await expect(page.getByRole('article', { name: 'Live reply' })).toHaveCount(0)
  await expect(page.getByText(replyMarker)).toHaveCount(0)
  await expect(stop).toHaveCount(0)
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
    prompt,
  )
  await expect(page.getByRole('button', { name: 'Send message' })).toBeEnabled()

  // Chromium's disconnect and the backend's lease cleanup can arrive after
  // the composer is ready. Observe the actual slot without retrying a turn.
  await expect
    .poll(() => slotAvailable(page.request), {
      message: 'Stopped turn released its review slot',
    })
    .toBe(true)
  await startSpecialistTurn(page, 'Triage a different demo refund request.')
  await finishTurn(page)
  await expect(
    page.getByText('Stopped waiting.', { exact: false }),
  ).toHaveCount(0)
})
