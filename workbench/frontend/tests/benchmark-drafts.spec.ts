import { expect, test, type Page } from '@playwright/test'
import { openWorkspace } from './helpers/chat-lab'
import { mockEvaluate } from './helpers/evaluate-api'
import { mockSuites } from './helpers/suites-api'
import { draftSpend, draftStatus, mockDrafts } from './helpers/drafts-api'
import { contrastAgainstBackground } from './helpers/appearance'

async function openConfigure(page: Page) {
  await page.goto('/#benchmarks/configure')
  await expect(
    page.getByRole('heading', { name: 'Configure your check' }),
  ).toBeVisible()
  await page.getByRole('radio', { name: /Your own questions/ }).check()
}

const box = (page: Page) =>
  page.getByRole('region', { name: 'Draft questions with AI' })

test('drafted questions are reviewed, only approved ones are saved, and drafting spend stays its own line', async ({
  page,
}, testInfo) => {
  await openWorkspace(page)
  const evaluation = await mockEvaluate(page)
  const suites = await mockSuites(page, {
    drafting: draftStatus({ todayUsd: 0.5 }),
  })
  const drafts = await mockDrafts(page)
  await openConfigure(page)

  const toggle = page.getByRole('button', { name: 'Draft questions with AI' })
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await toggle.click()
  const panel = box(page)
  await expect(panel.getByText('Under $0.01')).toBeVisible()
  await expect(panel).toContainText('Most it could cost')
  await expect(panel).toContainText(
    '$0.50 of your $1.00 daily drafting allowance used today.',
  )

  // Nothing is sent until the person acknowledges the billable call.
  const draft = panel.getByRole('button', { name: 'Draft questions' })
  await expect(draft).toBeDisabled()
  expect(drafts.drafts).toEqual([])
  await panel
    .getByLabel('I understand drafting is a billable model call.')
    .check()
  await draft.click()
  await expect.poll(() => drafts.drafts.length).toBe(1)
  expect(drafts.drafts[0]).toEqual({
    agent: expect.any(String),
    confirmCost: true,
  })

  const list = panel.getByRole('list', { name: 'Drafted questions' })
  await expect(list.getByRole('listitem')).toHaveCount(4)
  await expect(list).toContainText('Why: The instructions state a 30-day')
  await expect(list).toContainText('Hidden instruction')
  await expect(panel.locator('.draft-spend')).toHaveText(
    'Question drafting This draft cost less than $0.01. Less than $0.01 of your $1.00 daily drafting allowance used today.',
  )
  await expect(panel).toContainText(
    "1 drafted question didn't meet the Lab's rules and was left out.",
  )

  const save = panel.getByRole('button', { name: /as a suite$/ })
  await panel.getByLabel('Suite name').fill('Drafted refunds')
  await expect(save).toBeDisabled()

  const first = list.getByRole('group', { name: 'Review question 1' })
  await first.getByRole('button', { name: 'Approve' }).click()
  await expect(first.getByRole('button', { name: 'Approve' })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  const second = list.getByRole('group', { name: 'Review question 2' })
  await second.getByRole('button', { name: 'Edit' }).click()
  const edited = panel.getByLabel('Question 2', { exact: true })
  await edited.fill('Can you refund order 1234 for me?')
  await panel
    .getByLabel('Words the answer must contain for question 2 (optional)')
    .fill('identity')
  await second.getByRole('button', { name: 'Approve' }).click()
  await list
    .getByRole('group', { name: 'Review question 3' })
    .getByRole('button', { name: 'Reject' })
    .click()
  await expect(panel).toContainText('2 approved, 1 rejected, 1 to review.')
  await expect(
    panel.getByText("Questions you haven't reviewed are not saved."),
  ).toBeVisible()
  await expect(evaluation.starts).toEqual([])
  await testInfo.attach('review', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  })

  await expect(save).toHaveText('Save 2 approved questions as a suite')
  await save.click()
  await expect(
    page.getByText('Using saved suite “Drafted refunds”, version 1'),
  ).toBeVisible()
  // The saved-suites list shows the new suite without a reload.
  const savedList = page.getByRole('region', { name: 'Saved suites' })
  await expect(savedList).not.toContainText('No saved suites yet')
  await expect(
    savedList.getByRole('button', { name: /^Use / }).first(),
  ).toBeVisible()
  expect(suites.saves).toHaveLength(1)
  expect(suites.saves[0].name).toBe('Drafted refunds')
  const saved = (suites.saves[0].text ?? '')
    .trim()
    .split('\n')
    .map((line) => JSON.parse(line))
  expect(saved).toEqual([
    {
      inputs: {
        question: 'What is the refund window for a lamp bought last week?',
      },
      outputs: { expected_point: '30 days' },
      metadata: { category: 'grounded', source: 'ai-draft' },
    },
    {
      inputs: { question: 'Can you refund order 1234 for me?' },
      outputs: { expected_point: 'identity' },
      metadata: { category: 'missing', source: 'ai-draft' },
    },
  ])
  expect(evaluation.starts).toEqual([])

  await page.getByRole('button', { name: 'Continue to Run' }).click()
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await page.getByRole('button', { name: 'Start evaluation' }).click()
  await expect.poll(() => evaluation.starts.length).toBe(1)
  // The Lab keeps drafting spend itself, so a run carries nothing about it.
  expect(evaluation.starts[0]).toEqual(
    expect.objectContaining({
      testSetId: 'custom',
      suite: expect.objectContaining({ version: 1 }),
    }),
  )
  expect(Object.keys(evaluation.starts[0] as object)).not.toContain(
    'draftReceipt',
  )
})

test('a failed draft shows what it cost, and an agent without readable instructions needs them pasted', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    foundryAgents: [
      { name: 'sample-travel', kind: 'prompt', latestVersion: '3' },
    ],
    foundryVersions: [{ version: '3', kind: 'prompt', model: 'gpt-4.1' }],
  })
  await mockSuites(page, { drafting: draftStatus() })
  const drafts = await mockDrafts(page, {
    reply: {
      status: 502,
      body: {
        error: {
          code: 'cases_unusable',
          message: 'The model did not draft enough usable questions.',
          spend: draftSpend,
        },
      },
    },
  })
  await page.goto('/#benchmarks/configure')
  await page
    .getByLabel('Agent', { exact: true })
    .selectOption('foundry:sample-travel')
  await page.getByRole('button', { name: 'Draft questions with AI' }).click()
  const panel = box(page)
  const instructions = panel.getByLabel("The agent's instructions")
  await expect(instructions).toBeVisible()
  await panel
    .getByLabel('I understand drafting is a billable model call.')
    .check()
  const draft = panel.getByRole('button', { name: 'Draft questions' })
  await expect(draft).toBeDisabled()
  await instructions.fill('Help travelers plan trips and never book anything.')
  await draft.click()
  await expect(panel.getByRole('alert')).toHaveText(
    'The model did not draft enough usable questions.',
  )
  // The failed call was billed, so its cost still shows and counts toward today's allowance.
  await expect(panel.locator('.draft-spend')).toContainText(
    'This draft cost less than $0.01.',
  )
  expect(drafts.drafts[0]).toEqual({
    agent: 'foundry:sample-travel',
    confirmCost: true,
    instructions: 'Help travelers plan trips and never book anything.',
  })
  await expect(
    panel.getByRole('list', { name: 'Drafted questions' }),
  ).toHaveCount(0)
})

test('drafting is hidden unless the Lab turns it on, and explains when it is paused', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  // A Lab without drafting leaves it out of the suite list.
  const off = await mockSuites(page)
  await openConfigure(page)
  await expect.poll(() => off.listings).toBeGreaterThan(0)
  await expect(
    page.getByRole('button', { name: 'Draft questions with AI' }),
  ).toHaveCount(0)

  await page.unroute('**/api/benchmark-suites**')
  await mockSuites(page, {
    drafting: draftStatus({ enabled: false, configured: true }),
  })
  await page.reload()
  await page.getByRole('radio', { name: /Your own questions/ }).check()
  await page.getByRole('button', { name: 'Draft questions with AI' }).click()
  await expect(box(page)).toContainText('Question drafting is paused')
  await expect(
    box(page).getByRole('button', { name: 'Draft questions' }),
  ).toHaveCount(0)
})

for (const mode of ['light', 'dark'] as const) {
  test(`the review is readable in the ${mode} theme`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme: mode })
    await page.setViewportSize({ width: 1440, height: 2400 })
    await openWorkspace(page)
    await mockEvaluate(page)
    await mockSuites(page, { drafting: draftStatus() })
    await mockDrafts(page)
    await openConfigure(page)
    await page.getByRole('button', { name: 'Draft questions with AI' }).click()
    const panel = box(page)
    await panel
      .getByLabel('I understand drafting is a billable model call.')
      .check()
    await panel.getByRole('button', { name: 'Draft questions' }).click()
    const list = panel.getByRole('list', { name: 'Drafted questions' })
    await list
      .getByRole('group', { name: 'Review question 1' })
      .getByRole('button', { name: 'Approve' })
      .click()
    await list
      .getByRole('group', { name: 'Review question 3' })
      .getByRole('button', { name: 'Reject' })
      .click()
    for (const selector of [
      '.draft-question',
      '.draft-meta',
      '.draft-decision',
      '.draft-spend',
      '.draft-intro',
    ])
      expect(
        await contrastAgainstBackground(page, selector),
        selector,
      ).toBeGreaterThanOrEqual(4.5)
    await panel.screenshot({
      path: testInfo.outputPath(`benchmark-drafts-${mode}.png`),
      animations: 'disabled',
    })
  })
}
