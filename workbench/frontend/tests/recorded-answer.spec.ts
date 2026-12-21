import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { openWorkspace } from './helpers/chat-lab'
import { tryExampleWithAgent } from './helpers/navigation'
import { guidedReview, screenshot } from './fixtures'
import { demoScenarios } from '../src/demo-scenarios'

const demoAgentLabel = guidedReview.label

const data = JSON.parse(
  await readFile(
    new URL('../../recorded_answers.json', import.meta.url),
    'utf8',
  ),
)
const scenario = demoScenarios[0]
const recorded = data.answers.find(
  (item: { template_id: string }) => item.template_id === scenario.templateId,
)
const docsUrl = 'https://example.com/docs/zero-to-first-reply.md'

// Answers the way the preview server does, from the real checked-in file.
async function serveRecordedAnswers(page: Page) {
  const calls: string[] = []
  await page.route('**/api/recorded-answers/*', (route) => {
    calls.push(new URL(route.request().url()).pathname)
    return route.fulfill({
      json: {
        ...recorded,
        label: `Recorded answer from a live run on ${recorded.recorded_on} (served by ${recorded.model}). No model was called.`,
        docs_url: docsUrl,
      },
    })
  })
  return calls
}

const tryFirstExample = (page: Page) =>
  tryExampleWithAgent(page, demoAgentLabel)

test('local preview shows a labelled recorded answer for Try example and calls no model', async ({
  page,
}, testInfo) => {
  const state = await openWorkspace(page, { preview: true })
  const calls = await serveRecordedAnswers(page)
  await tryFirstExample(page)

  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
    scenario.input,
  )
  // A short, honest pause first, so it does not pass as a live answer.
  await expect(page.locator('.recorded-loading')).toContainText(
    'Loading the recorded answer',
  )
  const label = page.locator('.recorded-label')
  await expect(label).toHaveText(
    `Recorded answer from a live run on ${recorded.recorded_on} (served by ${recorded.model}). No model was called. How to get a live answer`,
    { timeout: 5000 },
  )
  await expect(
    label.getByRole('link', { name: 'How to get a live answer' }),
  ).toHaveAttribute('href', docsUrl)
  await expect(page.locator('.recorded-loading')).toHaveCount(0)

  // It looks like any answer, but it is marked and cannot be rated or retried.
  const answer = page.locator('.assistant-message')
  await expect(answer).toHaveCount(1)
  await expect(answer.locator('.message-markdown')).toContainText(
    'Northwind Logistics',
  )
  await expect(answer.locator('.recorded-chip')).toHaveText('Recorded')
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /helpful/i })).toHaveCount(0)
  await expect(page.locator('.demo-expected .demo-brief-note')).toContainText(
    'The recorded answer below is a real past answer, not a live one.',
  )

  expect(calls).toEqual([`/api/recorded-answers/${scenario.templateId}`])
  expect(state.requests).toEqual([])
  await screenshot(page, testInfo, 'recorded-answer.png')
})

test('a deployed Lab never asks for or shows a recorded answer', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  const calls = await serveRecordedAnswers(page)
  await tryFirstExample(page)

  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
    scenario.input,
  )
  await page.waitForTimeout(1600)
  await expect(page.locator('.recorded-label')).toHaveCount(0)
  await expect(page.locator('.recorded-loading')).toHaveCount(0)
  await expect(page.locator('.assistant-message')).toHaveCount(0)
  expect(calls).toEqual([])
  expect(state.requests).toEqual([])
})
