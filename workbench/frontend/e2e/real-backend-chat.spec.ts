import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'

// The page runs in a real browser against the real app (private mode). Only the
// model is fake, so nothing here reaches Azure.
const promptMarker = 'PROMPT-MARKER-4419'
const replyMarker = 'REPLY-MARKER-7731'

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

  await page.goto('/#chat')
  await expect(
    page.getByRole('heading', { name: 'No agents enabled for Chat' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Open Agent library' }).click()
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
  await expect(
    page.getByText('Let the Lab choose', { exact: true }),
  ).toBeVisible()
  await workspace.getByRole('button', { name: 'Chat', exact: true }).click()
  // Enabling a second agent offers Auto-Route without leaving basic chat.
  await page
    .getByRole('button', { name: 'Customer Support', exact: true })
    .click()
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
  await workspace
    .getByRole('button', { name: 'Agent library', exact: true })
    .click()
  await page
    .getByRole('button', { name: 'Disable Finance & Billing for Chat' })
    .click()
  await expect(
    page.getByText('Let the Lab choose', { exact: true }),
  ).toHaveCount(0)
  await page.reload()
  await workspace.getByRole('button', { name: 'Chat', exact: true }).click()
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
  const message = page.getByRole('textbox', { name: 'Message' })
  await expect(message).toBeVisible()

  const turn = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === '/api/reviews' &&
      response.request().method() === 'POST',
  )
  await message.fill(
    `Triage ticket SUP-DEMO-8841. ${promptMarker} asks for a refund.`,
  )
  await message.press('Enter')

  const reply = await turn
  expect(reply.status()).toBe(200)
  expect(reply.headers()['content-type']).toContain('text/event-stream')
  await expect(page.getByText(replyMarker).first()).toBeVisible()
  await expect(
    page.getByText('to the regional duty manager.').first(),
  ).toBeVisible()
  expect(failedCalls).toEqual([])

  const log = readFileSync(process.env.E2E_LOG_FILE ?? '', 'utf8')
  expect(log).toContain('/api/reviews')
  for (const text of [promptMarker, replyMarker, 'SUP-DEMO-8841'])
    expect(log).not.toContain(text)
})
