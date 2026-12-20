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

  await page.goto('/#chat')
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
