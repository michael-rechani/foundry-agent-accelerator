import { expect, test } from '@playwright/test'
import { docsScreenshot } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { labReport, mockEvaluate, run } from './helpers/evaluate-api'
import { benchmarkNav } from './helpers/navigation'

test.use({ storageState: { cookies: [], origins: [] } })

for (const colorScheme of ['light', 'dark'] as const) {
  test(`desktop benchmark overview and guided steps in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    const evaluation = await mockEvaluate(page, {
      foundryAgents: [
        { name: 'support-agent', kind: 'prompt', latestVersion: '3' },
      ],
      foundryVersions: [
        { version: '3', kind: 'prompt', model: 'gpt-4.1' },
        { version: '2', kind: 'prompt', model: 'gpt-4.1' },
      ],
      polls: [
        run({
          agent: 'foundry:support-agent@2',
          testSetId: 'custom',
          state: 'done',
          progress: { done: 2, total: 2 },
          report: labReport(),
        }),
      ],
    })
    await page.goto('/')
    await expect(
      page.getByRole('heading', { name: 'Benchmarks', level: 1 }),
    ).toBeVisible()
    await expect(
      page.getByText('Loading workspace configuration...'),
    ).toBeHidden()
    await expect(
      page.getByRole('heading', { name: 'No runs in this Lab yet' }),
    ).toBeVisible()
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-overview-${colorScheme}.png`,
    )

    const flow = benchmarkNav(page).getByRole('list', {
      name: 'Benchmark workflow',
    })
    const connect = flow.getByRole('link', { name: 'Connect' })
    await connect.focus()
    await page.keyboard.press('Tab')
    await expect(flow.getByRole('link', { name: 'Configure' })).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await page.keyboard.press('Enter')
    await expect(connect).toHaveAttribute('aria-current', 'step')
    await expect(
      page.getByRole('heading', { name: 'Connect an agent' }),
    ).toBeFocused()
    await page
      .getByRole('combobox', { name: 'Foundry agent', exact: true })
      .selectOption('support-agent')
    await page
      .getByRole('combobox', { name: 'Pinned version', exact: true })
      .selectOption('2')
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-connect-${colorScheme}.png`,
    )

    await page.getByRole('button', { name: 'Continue to Configure' }).click()
    await expect(
      page.getByRole('heading', { name: 'Configure your check' }),
    ).toBeFocused()
    await expect(page.getByLabel('Agent', { exact: true })).toHaveValue(
      'foundry:support-agent',
    )
    await expect(page.getByLabel('Foundry version')).toHaveValue('2')
    const questions = page.getByRole('textbox', {
      name: 'Your own test questions',
      exact: true,
    })
    await questions.fill('What is the refund policy?\nWhen should I escalate?')
    await page
      .getByLabel('Expected point for question 1 (optional)')
      .fill('Refunds require a receipt.')
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-configure-${colorScheme}.png`,
    )
    await page.getByRole('button', { name: 'Continue to Run' }).click()
    await expect(page).toHaveURL(/#benchmarks\/run$/)
    await expect(
      page.getByRole('heading', { name: 'Evaluate an agent' }),
    ).toBeVisible()
    await expect(questions).toHaveValue(
      'What is the refund policy?\nWhen should I escalate?',
    )
    expect(evaluation.starts).toEqual([])
    await page.getByRole('button', { name: 'Start Quick Check' }).click()
    await expect.poll(() => evaluation.starts.length).toBe(1)
    expect(evaluation.starts[0]).toMatchObject({
      agent: 'foundry:support-agent@2',
      testSetId: 'custom',
      customQuestions: [
        {
          question: 'What is the refund policy?',
          expectedPoint: 'Refunds require a receipt.',
        },
        'When should I escalate?',
      ],
    })
    await flow.getByRole('link', { name: 'Analyze' }).click()
    await expect(
      page.getByRole('heading', { name: 'Analyze your run', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByText(
        'Saved in this Lab. It is not one of the reference reports.',
      ),
    ).toBeVisible()
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-results-${colorScheme}.png`,
    )
    await flow.getByRole('link', { name: 'Compare' }).click()
    await expect(
      page.getByRole('link', { name: 'Open Trends', exact: true }),
    ).toBeVisible()
    await flow.getByRole('link', { name: 'Improve' }).click()
    await expect(
      page.getByRole('link', { name: 'Review scorecards' }),
    ).toBeVisible()
    await page.goBack()
    await expect(flow.getByRole('link', { name: 'Compare' })).toHaveAttribute(
      'aria-current',
      'step',
    )
    await flow.getByRole('link', { name: 'Configure' }).click()
    await expect(questions).toHaveValue(
      'What is the refund policy?\nWhen should I escalate?',
    )
    await expect(
      page.getByLabel('Expected point for question 1 (optional)'),
    ).toHaveValue('Refunds require a receipt.')
    await page
      .getByLabel('Agent', { exact: true })
      .selectOption('created-my-agent')
    await page.getByRole('button', { name: 'Continue to Run' }).click()
    await expect(page.getByLabel('Agent', { exact: true })).toHaveValue(
      'created-my-agent',
    )
    await expect(
      page.getByRole('button', { name: 'Start evaluation' }),
    ).toBeVisible()
    await flow.getByRole('link', { name: 'Compare' }).click()
    await page.reload()
    await expect(
      page.getByRole('heading', { name: 'Compare under the same conditions' }),
    ).toBeVisible()
    expect(evaluation.starts).toHaveLength(1)
  })

  test(`desktop populated overview in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    await mockEvaluate(page, {
      saved: [
        {
          runId: 'run-1',
          agent: 'foundry:support-agent@2',
          label: 'Support agent',
          state: 'done',
          finishedAt: '2026-12-28T18:00:00Z',
          headline: 'Checks completed',
        },
      ],
      polls: [
        run({
          agent: 'foundry:support-agent@2',
          state: 'done',
          report: labReport(),
        }),
      ],
    })
    await page.goto('/#benchmarks')
    const table = page.getByRole('table', { name: 'Recent Lab runs' })
    await expect(table.getByText('Loading metrics…')).toBeHidden()
    await expect(table.getByText('Lab run', { exact: true })).toBeVisible()
    await expect(
      table.getByText('Latest for this agent', { exact: false }),
    ).toBeVisible()
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-populated-${colorScheme}.png`,
    )
    await table.getByRole('button', { name: 'Open result' }).click()
    await expect(
      page.getByRole('heading', { name: 'Analyze your run' }),
    ).toBeVisible()
  })
}

test('a configuration failure is recoverable without losing the guided step', async ({
  page,
}) => {
  const state = await openWorkspace(page, { startup: 'failed' })
  await mockEvaluate(page)
  await page.goto('/#benchmarks/configure')
  const error = page
    .getByRole('alert')
    .filter({ hasText: 'Retry, or ask the Lab owner' })
  await expect(error).toBeVisible()
  await expect(
    benchmarkNav(page).getByRole('link', { name: 'Configure' }),
  ).toHaveAttribute('aria-current', 'step')
  await error.getByRole('button', { name: 'Retry' }).click()
  await expect(error).toBeHidden()
  await expect(
    page.getByRole('heading', { name: 'Configure your check' }),
  ).toBeVisible()
  expect(state.configRequests).toBe(2)
})

test('Connect exposes permission failures and recovery without changing the pin', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  let denied = true
  await page.route('**/api/evaluate/agents?source=foundry', (route) =>
    route.fulfill(
      denied
        ? {
            status: 403,
            json: {
              error: {
                code: 'forbidden',
                message: 'The Lab identity cannot read this project.',
              },
            },
          }
        : { json: [] },
    ),
  )
  await page.goto('/#benchmarks/connect')
  await expect(page.getByRole('alert')).toContainText('Foundry permissions')
  await expect(
    page.getByRole('button', { name: 'Continue to Configure' }),
  ).toBeDisabled()
  denied = false
  await page.getByRole('button', { name: 'Reload Foundry agents' }).click()
  await expect(
    page.getByText('No agents are available in the connected project.', {
      exact: false,
    }),
  ).toBeVisible()
  await page
    .getByRole('button', { name: 'Configure a Lab agent instead' })
    .click()
  await expect(
    page.getByRole('heading', { name: 'Configure your check' }),
  ).toBeVisible()
})

test('overview keeps missing metrics unavailable and selects the latest run per target', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    saved: [
      {
        runId: 'old',
        agent: 'same-target',
        label: 'Earlier run',
        state: 'done',
        finishedAt: '2026-12-20T18:00:00Z',
        headline: '',
      },
      {
        runId: 'run-1',
        agent: 'same-target',
        label: 'Latest run',
        state: 'failed',
        finishedAt: '2026-12-28T18:00:00Z',
        headline: '',
      },
    ],
    polls: [run({ state: 'failed', report: null, spentUsd: null })],
  })
  await page.goto('/#benchmarks')
  const table = page.getByRole('table', { name: 'Recent Lab runs' })
  await expect(table.getByRole('row')).toHaveCount(2)
  await expect(
    table.getByRole('cell').filter({ hasText: /^Not measured/ }),
  ).toHaveCount(3)
  await expect(table.getByText('Earlier run')).toHaveCount(0)
  await expect(table.getByText('Did not finish', { exact: true })).toBeVisible()
})

test('overview offers an explicit retry for a failed run-list read', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  let fail = true
  await page.route('**/api/evaluate/runs', (route) =>
    route.fulfill(
      fail
        ? {
            status: 503,
            json: { error: { message: 'Saved runs are unavailable.' } },
          }
        : { json: [] },
    ),
  )
  await page.goto('/#benchmarks')
  await expect(page.getByRole('alert')).toContainText(
    'Saved runs are unavailable.',
  )
  fail = false
  await page.getByRole('button', { name: 'Reload runs' }).click()
  await expect(
    page.getByRole('heading', { name: 'No runs in this Lab yet' }),
  ).toBeVisible()
})
