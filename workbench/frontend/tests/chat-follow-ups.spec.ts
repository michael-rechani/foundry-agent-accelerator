import { expect, test, type Page } from '@playwright/test'
import { agent, openWorkspace } from './helpers/chat-lab'
import { openLibrary, openPreviewInChat } from './helpers/library-lab'
import { support, templateById } from './helpers/catalog'

async function openSupportAnswer(page: Page) {
  const state = await openLibrary(page, { libraryPreview: true })
  await openPreviewInChat(page, support.label)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.chat.length).toBe(1)
  await expect(page.getByRole('group', { name: 'Next steps' })).toBeVisible()
  return state
}

test('the Customer Support agent offers next steps that send in one click', async ({
  page,
}) => {
  const state = await openSupportAnswer(page)

  const steps = page.getByRole('group', { name: 'Next steps' })
  await expect(
    steps.getByRole('button', { name: 'Who approves the credit?' }),
  ).toBeVisible()

  const box = page.getByRole('textbox', { name: 'Message', exact: true })
  await box.fill('A half-written thought')
  await steps.getByRole('button', { name: 'Draft a customer reply' }).click()
  await expect.poll(() => state.chat.length).toBe(2)
  expect(state.chat[1].agent_id).toBe('library-customer-support-escalation')
  expect(state.chat[1].input).toContain(
    'without promising a credit or fix time',
  )
  await expect(box).toHaveValue('A half-written thought')
  await expect(page.getByRole('group', { name: 'Next steps' })).toHaveCount(1)
})

for (const outcome of ['failed', 'stopped'] as const) {
  test(`a ${outcome} follow-up keeps the draft and existing answer without retrying`, async ({
    page,
  }) => {
    await openSupportAnswer(page)
    let requests = 0
    await page.route('**/api/reviews', async (route) => {
      requests++
      if (outcome === 'failed')
        await route.fulfill({ status: 503, json: { error: 'agents_busy' } })
    })
    const box = page.getByRole('textbox', { name: 'Message', exact: true })
    const steps = page.getByRole('group', { name: 'Next steps' })
    await box.fill('A half-written thought')
    await steps
      .getByRole('button', { name: 'Questions for engineering' })
      .click()
    await expect.poll(() => requests).toBe(1)
    if (outcome === 'stopped') {
      for (const button of await steps.getByRole('button').all())
        await expect(button).toBeDisabled()
      await box.fill('Edited while waiting')
      await page.getByRole('button', { name: 'Stop waiting' }).click()
    }
    await expect(page.getByRole('alert')).toBeVisible()
    await expect(box).toHaveValue(
      outcome === 'stopped' ? 'Edited while waiting' : 'A half-written thought',
    )
    await expect(page.locator('.turn')).toHaveCount(1)
    await expect(page.locator('.assistant-message')).toContainText(
      'ILLUSTRATIVE ANSWER',
    )
    await expect(
      steps.getByRole('button', { name: 'Questions for engineering' }),
    ).toBeEnabled()
    expect(requests).toBe(1)
  })
}

test('the Document Assistant offers next steps that send in one click', async ({
  page,
}) => {
  const extractor = templateById('document-intake')
  const state = await openLibrary(page, { libraryPreview: true })
  await openPreviewInChat(page, extractor.label)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.chat.length).toBe(1)

  const steps = page.getByRole('group', { name: 'Next steps' })
  await expect(steps).toBeVisible()
  await expect(
    steps.getByRole('button', { name: 'Return as clean JSON' }),
  ).toBeVisible()
  await expect(
    steps.getByRole('button', { name: 'What is still missing?' }),
  ).toBeVisible()
  await expect(
    steps.getByRole('button', { name: 'Draft a handoff note' }),
  ).toBeVisible()

  await steps.getByRole('button', { name: 'Return as clean JSON' }).click()
  await expect.poll(() => state.chat.length).toBe(2)
  expect(state.chat[1].agent_id).toBe('library-document-intake')
  expect(state.chat[1].input).toContain('structured JSON')
})

test('agents without a guided conversation show no next steps', async ({
  page,
}) => {
  const customAgent = {
    ...agent,
    id: 'custom-intake-helper',
    label: 'Custom intake helper',
  }
  const state = await openWorkspace(page, {
    config: {
      agents: [customAgent],
      default_agent: customAgent.id,
    },
  })
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Summarize this note.')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.requests.length).toBe(1)
  await expect(page.locator('.assistant-message')).toBeVisible()
  await expect(page.getByRole('group', { name: 'Next steps' })).toHaveCount(0)
})
