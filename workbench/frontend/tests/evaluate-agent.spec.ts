import { readFile } from 'node:fs/promises'
import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { guidedReview } from './fixtures'
import { seedAppearance } from './helpers/appearance'
import { openWorkspace } from './helpers/chat-lab'
import {
  blockedByFilter,
  labReport,
  mockEvaluate,
  openStatus,
  run,
  testSets,
  type EvaluateMock,
} from './helpers/evaluate-api'
import {
  continueToRun,
  editConfiguration,
  followLink,
  openAgentLibrary,
  openBuild,
  openEvaluate,
  openExperiments,
  revealAgentActions,
  runSummary,
  setupSteps,
  waitForLab,
} from './helpers/navigation'

// Set EVALUATE_SHOTS to a folder outside the repo to keep real screenshots of each state.
async function shot(page: Page, testInfo: TestInfo, name: string) {
  const folder = process.env.EVALUATE_SHOTS
  if (!folder) return
  await page.screenshot({
    path: `${folder}/${name}.png`,
    fullPage: true,
    animations: 'disabled',
  })
  void testInfo
}

async function openEvaluateView(page: Page, options: EvaluateMock = {}) {
  await openWorkspace(page)
  const mock = await mockEvaluate(page, options)
  await openEvaluate(page)
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
  ).toBeVisible()
  return mock
}

// Settings change in Configure; Run shows a summary of them.
async function openConfigureView(page: Page, options: EvaluateMock = {}) {
  const mock = await openEvaluateView(page, options)
  await editConfiguration(page)
  return mock
}

const start = (page: Page) =>
  page.getByRole('button', { name: 'Start evaluation' })
const next = (page: Page) =>
  page.getByRole('button', { name: 'Continue to Run' })

const customerEndpoint = {
  id: 'endpoint:contoso-support',
  label: 'Customer endpoint: Contoso support API',
  kind: 'customer-endpoint',
  protocol: 'responses',
  auth: 'managed-identity',
  priceModel: 'gpt-4.1-mini',
  timeoutSeconds: 60,
  maxOutputTokens: 1000,
  maxCallsPerDay: 50,
  evidence: {
    answers: 'measured',
    latency: 'measured',
    tokens: 'measured when the endpoint reports usage, otherwise unavailable',
    cost: 'estimated at the gpt-4.1-mini list price',
    tools: 'unavailable',
  },
}

for (const mode of ['light', 'dark']) {
  test(`Foundry Quick Check selects a pinned version and shows a stopped scorecard (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    const target = 'foundry:sample-travel@2'
    const timedOut = mode === 'dark'
    const result = labReport()
    const marker = 'foundry-quick-check'
    result.baseline_config_id = marker
    result.configs[0].id = marker
    result.configs[0].label = 'sample-travel@2'
    result.configs[0].agent = 'sample-travel@2'
    // The answered run is through a model router, so the scorecard names the model that answered.
    result.configs[0].model = timedOut ? 'gpt-4.1-mini' : 'model-router'
    result.configs[0].tools = []
    result.configs[0].instructions_version = null
    result.title = 'sample-travel@2: Quick Check — indicative'
    result.created_at = '2026-12-20T09:00:04Z'
    result.dataset = {
      id: 'lab-custom-run-1',
      fingerprint: null,
      case_count: timedOut ? 1 : 2,
      categories: timedOut
        ? { 'Answer contains': 1 }
        : { 'Answer contains': 1, 'Answer present': 1 },
    }
    result.results = [
      {
        config_id: marker,
        scoring_mode: 'quick_check',
        repeats: 1,
        case_count: result.dataset.case_count,
        pass_rate: timedOut
          ? null
          : { mean: 1, min: 1, max: 1, per_repeat: [1] },
        category_pass_rates: {
          'Answer contains': timedOut ? null : 1,
          ...(!timedOut && { 'Answer present': null }),
        },
        judge_score: null,
        // The answered reply was streamed, so it has a time to first token; the timed-out one has none.
        latency_s: timedOut
          ? null
          : {
              p50: 2.4,
              p95: 2.4,
              first_reply_p50: 0.8,
              first_reply_measured: 1,
            },
        cold_start_s: null,
        tokens: timedOut ? null : { input_mean: 1200, output_mean: 4096 },
        cost_per_100_conversations_usd: timedOut ? null : 0.70336,
        case_measurements: [
          {
            case_id: 'your-question-1',
            category: 'Answer contains',
            repeat: 1,
            latency_s: timedOut ? null : 2.4,
            input_tokens: timedOut ? null : 1200,
            output_tokens: timedOut ? null : 4096,
            cost_usd: timedOut ? null : 0.0070336,
            ...(!timedOut && { output_limited: true, first_reply_s: 0.8 }),
            ...(timedOut && { retries: 1 }),
          },
        ],
        reliability: timedOut
          ? {
              attempts: 1,
              errors: 1,
              error_rate: 1,
              timeouts: 1,
              timeout_rate: 1,
              retried: 1,
              retry_rate: 1,
              retries: 1,
            }
          : {
              attempts: 2,
              errors: 0,
              error_rate: 0,
              timeouts: 0,
              timeout_rate: 0,
              retried: 0,
              retry_rate: 0,
              retries: 0,
            },
        case_agreement: null,
        cost_per_successful_task_usd: timedOut ? null : 0.0070336,
        failed_cases: [
          {
            case_id: timedOut ? 'your-question-1' : 'your-question-2',
            category: timedOut ? 'Answer contains' : 'Answer present',
            repeat: 1,
            reason: timedOut
              ? 'the agent did not answer in time'
              : blockedByFilter,
          },
        ],
        router_picks: timedOut ? null : { 'gpt-5-mini': 1 },
      },
    ]
    result.provenance = {
      built_with_commit: null,
      built_with_dirty_tree: null,
      model_revision: null,
      models_reported: timedOut ? null : { [marker]: ['gpt-5-mini'] },
      runner: 'Lab Evaluate page',
    }
    if (!timedOut)
      result.results[0].case_measurements?.push({
        case_id: 'your-question-2',
        category: 'Answer present',
        repeat: 1,
        latency_s: null,
        input_tokens: null,
        output_tokens: null,
        cost_usd: null,
      })
    result.notes = [
      `Checks used: answer contains (literal text): ${timedOut ? 0 : 1}; answer present: 0.`,
    ]
    const active = run({
      agent: target,
      testSetId: 'custom',
      progress: { done: timedOut ? 1 : 2, total: 3 },
      capUsd: 1,
      spentUsd: timedOut ? null : 0.0070336,
      unknownCostQuestions: timedOut ? 1 : 0,
      unknownCostEstimateUsd: timedOut ? 0.00775 : 0,
    })
    const mock = await openConfigureView(page, {
      foundryAgents: [
        { name: 'sample-travel', kind: 'prompt', latestVersion: '3' },
        { name: 'sample-hosted', kind: 'hosted', latestVersion: '1' },
      ],
      foundryVersions: [
        { version: '3', kind: 'prompt', model: 'gpt-4.1' },
        { version: '2', kind: 'prompt', model: 'gpt-4.1-mini' },
      ],
      polls: [active],
    })
    await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
    const picker = page.getByLabel('Agent', { exact: true })
    await expect(
      picker.locator('optgroup[label="Your Foundry agents"]'),
    ).toHaveCount(1)
    // Lab samples and Foundry agents are told apart, even when a sample is also deployed in Foundry.
    await expect(
      picker.locator('optgroup[label="Lab sample agents (run by the Lab)"]'),
    ).toHaveCount(1)
    await expect(
      picker.locator('option[value="foundry:sample-hosted"]'),
    ).toHaveText('sample-hosted · Foundry hosted agent')
    await expect(
      page.getByText(/so the same agent can appear in both lists/),
    ).toBeVisible()
    await picker.selectOption('foundry:sample-travel')
    const version = page.getByLabel('Foundry version')
    await expect(version).toHaveValue('3')
    await version.selectOption('2')
    await expect(page.getByText(/This is not practice mode/)).toBeVisible()
    await expect(page.getByRole('radio')).toHaveCount(0)
    await page
      .getByLabel('Your own test questions')
      .fill(
        'Where can I find the sample itinerary?\nWhat should I bring?\nWhen does it start?',
      )
    const phrase = page.getByLabel(
      'Words the answer must contain for question 1 (optional)',
    )
    await expect(phrase).toHaveAccessibleDescription(/for example: 30 days/)
    await expect(
      page
        .getByText('Answer present: checks only that the agent replies.')
        .first(),
    ).toBeVisible()
    await phrase.fill('Describes the document types it supports')
    await expect(
      page.getByText(/This looks like a description of a good answer/),
    ).toContainText('No judge-based check is available')
    expect(mock.starts).toHaveLength(0)
    await phrase.fill('itinerary')
    await expect(page.getByText('Answer contains: “itinerary”')).toBeVisible()
    await expect(
      page.getByText(/This looks like a description of a good answer/),
    ).toHaveCount(0)
    await continueToRun(page)
    await expect(runSummary(page)).toContainText(
      'Your own questions · 3 questions',
    )
    const startCheck = page.getByRole('button', { name: 'Start Quick Check' })
    await expect(startCheck).toBeEnabled()
    await shot(page, testInfo, `quick-check-picker-${mode}`)
    await startCheck.click()
    await expect(
      page.getByRole('heading', { name: 'Quick Check for sample-travel v2' }),
    ).toBeVisible()
    await expect(
      page.getByRole('progressbar', { name: 'Test cases checked' }),
    ).toHaveAttribute('value', timedOut ? '1' : '2')
    await shot(page, testInfo, `quick-check-running-${mode}`)
    await page.route('**/api/evaluate/runs/run-1/stop', async (route) => {
      mock.stops++
      await page.route('**/api/evaluate/runs/run-1', (poll) =>
        poll.fulfill({ json: { ...active, state: 'stopped', report: result } }),
      )
      await route.fulfill({ json: { state: 'stopped' } })
    })
    await page.getByRole('button', { name: 'Stop', exact: true }).click()
    await expect(page.getByText('Indicative result')).toBeVisible()
    await expect(page.getByText('Ready to ship', { exact: true })).toHaveCount(
      0,
    )
    await expect(
      page.getByRole('heading', { name: 'sample-travel v2', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByText(
        timedOut ? /1 question attempted/ : /2 questions attempted/,
      ),
    ).toBeVisible()
    // Only a reply that came back names a model; the timed-out run has none to name.
    const answeredLine = page.locator('.ev-answered')
    if (timedOut) await expect(answeredLine).toHaveCount(0)
    else
      await expect(answeredLine).toHaveText('Answered by gpt-5-mini (1 of 1)')
    const questions = page.getByRole('region', { name: 'Question outcomes' })
    await expect(
      questions.getByText('Answer contains', { exact: true }),
    ).toBeVisible()
    const quality = page
      .getByRole('listitem')
      .filter({ hasText: 'Checks passed' })
    await expect(quality).toContainText(
      timedOut ? 'answers checked' : 'of 1 checked',
    )
    await expect(quality).toContainText(timedOut ? '1 timed out' : '1 blocked')
    await expect(quality.locator('.ev-tile-value')).toHaveText(
      timedOut ? '0' : '1',
    )
    // Reliability counts every question; a time that wasn't measured says so, never 0.
    const reliability = page.getByRole('region', { name: 'Reliability' })
    const cell = (key: string) =>
      reliability.locator(`[data-key="${key}"] .ev-reliability-value`)
    await expect(cell('errors')).toHaveText(timedOut ? '1 of 1' : '0 of 2')
    await expect(cell('retries')).toHaveText(timedOut ? '1 of 1' : '0 of 2')
    await expect(cell('first')).toHaveText(timedOut ? 'Not measured' : '0.8 s')
    await expect(cell('agreement')).toHaveText('Not measured')
    await expect(reliability).toContainText('Run two or more repeats')
    if (!timedOut)
      await expect(quality.page().getByText('First words: 0.8 s')).toBeVisible()
    await reliability.scrollIntoViewIfNeeded()
    await shot(page, testInfo, `quick-check-reliability-${mode}`)
    const outcome = questions.getByText(
      timedOut ? 'Timed out' : 'Passed · Output limit',
      { exact: true },
    )
    await expect(outcome).toBeVisible()
    await outcome.click()
    if (!timedOut)
      await expect(
        page.getByText(/Only the returned text was checked/),
      ).toBeVisible()
    await expect(
      page.getByText(
        timedOut
          ? 'Token counts unavailable'
          : 'Reported tokens: 1,200 input, 4,096 output',
      ),
    ).toBeVisible()
    await expect(
      page.getByText('Estimated token cost', { exact: true }),
    ).toBeVisible()
    const chart = { name: 'Pass rate of each repeat' }
    await expect(
      page.getByRole('figure', chart).or(page.getByRole('group', chart)),
    ).toHaveCount(0)
    await expect(
      page.getByText('The results below cover only what finished.', {
        exact: false,
      }),
    ).toBeVisible()
    await shot(page, testInfo, `quick-check-results-${mode}`)
    // The redacted export of the Quick Check: indicative, with the same count as the page.
    const [file] = await Promise.all([
      page.waitForEvent('download'),
      page
        .getByRole('group', { name: 'Export' })
        .getByRole('button', { name: 'Markdown', exact: true })
        .click(),
    ])
    const markdown = await readFile(await file.path(), 'utf8')
    expect(markdown).toContain('Quick Check — indicative')
    expect(markdown).toContain('@ version 2')
    expect(markdown).not.toContain('sample-travel')
    expect(markdown).not.toContain('gpt-4.1-mini')
    expect(markdown).not.toMatch(/ready to ship/i)
    if (!timedOut)
      expect(markdown).toContain('1 of 1 answer checked passed: 100%')
    await page.evaluate(() => {
      window.print = () => {}
    })
    await page.getByRole('button', { name: 'Print or save as PDF' }).click()
    await page.emulateMedia({ media: 'print' })
    await expect(page.getByTestId('report-print-view')).toBeVisible()
    await shot(page, testInfo, `quick-check-print-${mode}`)
    await page.evaluate(() => window.dispatchEvent(new Event('afterprint')))
    await page.emulateMedia({ media: 'screen' })
    expect(mock.stops).toBe(1)
    expect(mock.starts).toEqual([
      {
        agent: target,
        testSetId: 'custom',
        customQuestions: [
          {
            question: 'Where can I find the sample itinerary?',
            expectedPoint: 'itinerary',
          },
          'What should I bring?',
          'When does it start?',
        ],
      },
    ])
  })

  test(`Quick Check repeats scale the estimate and show agreement and a heatmap column per repeat (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    const target = 'foundry:sample-travel@2'
    const marker = 'foundry-quick-check'
    const result = labReport()
    result.baseline_config_id = marker
    result.configs[0] = {
      ...result.configs[0],
      id: marker,
      label: 'sample-travel@2',
      agent: 'sample-travel@2',
      model: 'gpt-4.1-mini',
      tools: [],
      instructions_version: null,
    }
    result.title = 'sample-travel@2: Quick Check — indicative'
    result.dataset = {
      id: 'lab-custom-run-1',
      fingerprint: null,
      case_count: 2,
      categories: { 'Answer contains': 1, 'Answer present': 1 },
    }
    const measured = (caseId: string, category: string, repeat: number) => ({
      case_id: caseId,
      category,
      repeat,
      latency_s: 1.2,
      input_tokens: 1200,
      output_tokens: 100,
      cost_usd: 0.00064,
    })
    // The second question passed in repeats 1 and 3 but not in repeat 2, so one of two questions agreed.
    result.results = [
      {
        config_id: marker,
        scoring_mode: 'quick_check',
        repeats: 3,
        case_count: 2,
        pass_rate: { mean: 0.8333, min: 0.5, max: 1, per_repeat: [1, 0.5, 1] },
        category_pass_rates: { 'Answer contains': 1, 'Answer present': 0.6667 },
        judge_score: null,
        latency_s: {
          p50: 1.2,
          p95: 1.2,
          first_reply_p50: 0.4,
          first_reply_measured: 6,
        },
        cold_start_s: null,
        tokens: { input_mean: 1200, output_mean: 100 },
        cost_per_100_conversations_usd: 0.064,
        case_measurements: [1, 2, 3].flatMap((repeat) => [
          measured('your-question-1', 'Answer contains', repeat),
          measured('your-question-2', 'Answer present', repeat),
        ]),
        reliability: {
          attempts: 6,
          errors: 0,
          error_rate: 0,
          timeouts: 0,
          timeout_rate: 0,
          retried: 0,
          retry_rate: 0,
          retries: 0,
        },
        case_agreement: { cases: 2, agreeing: 1, rate: 0.5 },
        cost_per_successful_task_usd: 0.000768,
        failed_cases: [
          {
            case_id: 'your-question-2',
            category: 'Answer present',
            repeat: 2,
            reason: 'empty answer',
            outcome: 'failed_check',
          },
        ],
        outcome_counts: {
          passed: 5,
          failed_check: 1,
          blocked_content_filter: 0,
          unanswered: 0,
          error_timeout: 0,
          error_incomplete: 0,
          error_unreachable: 0,
        },
        router_picks: null,
      },
    ]
    result.notes = [
      '2 of 2 questions were asked 3 of 3 planned times each, in a new conversation every time.',
      'Checks used: answer contains (literal text): 3; answer present: 3.',
    ]
    const running = run({
      agent: target,
      testSetId: 'custom',
      repeats: 3,
      progress: { done: 3, total: 6 },
      capUsd: 1,
      spentUsd: 0.00192,
      inFlight: true,
      cases: [1, 2, 3].map((index) => ({
        index,
        outcome: 'passed' as const,
        latencyMs: 1200,
        inputTokens: 1200,
        outputTokens: 100,
        estimatedCostUsd: 0.00064,
      })),
    })
    const mock = await openConfigureView(page, {
      foundryAgents: [
        { name: 'sample-travel', kind: 'prompt', latestVersion: '2' },
      ],
      foundryVersions: [
        { version: '2', kind: 'prompt', model: 'gpt-4.1-mini' },
      ],
      polls: [
        running,
        {
          ...running,
          state: 'done',
          inFlight: false,
          progress: { done: 6, total: 6 },
          finishedAt: '2026-12-20T09:01:00Z',
          report: result,
        },
      ],
    })
    await page
      .getByLabel('Agent', { exact: true })
      .selectOption('foundry:sample-travel')
    const questions = page.getByLabel('Your own test questions')
    await questions.fill(
      'What should I bring?\nWhen does it start?\nWho leads it?',
    )
    const repeats = page.getByLabel('Ask each question')
    await expect(repeats).toHaveValue('1')
    await expect(repeats).toHaveAccessibleDescription(
      /Ask two or more times to see whether answers hold up/,
    )
    const figures = page.locator('.eval-figures')
    await expect(figures).toContainText('About 6 calls')
    // Three questions asked four times are twelve conversations: over the $1 cap, so Start waits with a reason.
    await repeats.selectOption('4')
    await expect(figures).toContainText('About 24 calls')
    await expect(figures).toContainText('$1.20')
    await expect(page.locator('.eval-block-over_budget')).toBeVisible()
    await questions.fill('What should I bring?\nWhen does it start?')
    await repeats.selectOption('3')
    await expect(repeats).toHaveAccessibleDescription(
      /Each question is asked 3 times, in a new conversation every time, so calls and cost below are 3 times as high\./,
    )
    await expect(figures).toContainText('About 12 calls')
    await expect(figures).toContainText('$0.60')
    await expect(page.locator('.eval-block-over_budget')).toHaveCount(0)
    await shot(page, testInfo, `quick-check-repeats-picker-${mode}`)
    await continueToRun(page)
    await expect(runSummary(page)).toContainText(
      'Quick Check · each question asked 3 times',
    )
    await page.getByRole('button', { name: 'Start Quick Check' }).click()
    await expect(
      page.getByRole('status').filter({ hasText: 'answers checked' }),
    ).toContainText('3 of 6 answers checked (2 questions, each asked 3 times)')
    const live = page.locator('.eval-live-cases')
    await expect(live.getByRole('rowheader')).toHaveText([
      'Case 1 · Repeat 1',
      'Case 2 · Repeat 1',
      'Case 1 · Repeat 2',
      'Case 2 · Repeat 2',
      'Case 1 · Repeat 3',
      'Case 2 · Repeat 3',
    ])
    await shot(page, testInfo, `quick-check-repeats-running-${mode}`)
    const reliability = page.getByRole('region', { name: 'Reliability' })
    await expect(
      reliability.locator('[data-key="agreement"] .ev-reliability-value'),
    ).toHaveText('1 of 2')
    const heatmap = page.getByRole('region', { name: 'Failure heatmap' })
    await expect(heatmap.getByRole('columnheader')).toHaveText([
      'Case / category',
      'Repeat 1',
      'Repeat 2',
      'Repeat 3',
    ])
    await expect(page.getByText('Ready to ship', { exact: true })).toHaveCount(
      0,
    )
    await heatmap.scrollIntoViewIfNeeded()
    await shot(page, testInfo, `quick-check-repeats-results-${mode}`)
    expect(mock.starts).toEqual([
      {
        agent: target,
        testSetId: 'custom',
        customQuestions: ['What should I bring?', 'When does it start?'],
        repeats: 3,
      },
    ])
  })

  test(`Foundry discovery permission errors can be retried without blocking library agents (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    await openWorkspace(page)
    const mock = await mockEvaluate(page)
    const pattern = '**/api/evaluate/agents?source=foundry'
    await page.route(pattern, (route) =>
      route.fulfill({
        status: 403,
        json: {
          error: {
            code: 'foundry_permission_missing',
            message:
              "The Lab's managed identity doesn't have permission to read agents in the connected project. Ask your Lab admin or the project owner to give it the Foundry User role on that project. Role changes can take a few minutes, then reload.",
          },
        },
      }),
    )
    await openEvaluate(page)
    await expect(start(page)).toBeEnabled()
    await editConfiguration(page)
    await expect(page.getByRole('alert')).toContainText('Foundry User role')
    await expect(next(page)).toBeEnabled()
    await shot(page, testInfo, `quick-check-error-${mode}`)
    await page.unroute(pattern)
    await page.getByRole('button', { name: 'Reload Foundry agents' }).click()
    await expect(
      page.getByText(/No agents in the connected Foundry project/),
    ).toBeVisible()
    expect(mock.starts).toEqual([])
  })

  test(`a customer endpoint is its own group and says what a check can measure (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    const mock = await openConfigureView(page, {
      customerEndpoints: [customerEndpoint],
    })
    const picker = page.getByLabel('Agent', { exact: true })
    await expect(
      picker.locator('optgroup[label="Customer endpoints"] option'),
    ).toHaveText(['Contoso support API'])
    await picker.selectOption(customerEndpoint.id)
    const ready = page.getByRole('region', {
      name: 'What this check can measure',
    })
    await expect(ready).toContainText(
      'Not contacted yet. The first call happens when you start the check, over the Responses contract, with the Lab’s managed identity.',
    )
    const group = (words: string) =>
      ready.locator('.eval-ready-group').filter({
        has: page.getByText(words, { exact: true }),
      })
    await expect(group('Available').locator('dd')).toHaveText(
      'Answer checks, Reply time, Token usage',
    )
    await expect(group('Estimated').locator('dd')).toHaveText('Cost')
    await expect(group('Not available').locator('dd')).toHaveText('Tool calls')
    await expect(ready).toContainText(
      'Limits: a 60-second timeout and 1,000 output tokens per answer, 50 calls a day.',
    )
    await expect(page.getByRole('button', { name: /^Chat with/ })).toHaveCount(
      0,
    )
    await expect(page.locator('.benchmark-target')).toContainText(
      'Target: Customer endpoint: contoso-support',
    )
    await shot(page, testInfo, `customer-endpoint-${mode}`)

    await page.getByLabel('Your own test questions').fill('What is the SLA?')
    await next(page).click()
    await start(page).click()
    await expect.poll(() => mock.starts.length).toBe(1)
    expect(mock.starts[0]).toMatchObject({
      agent: customerEndpoint.id,
      testSetId: 'custom',
      customQuestions: ['What is the SLA?'],
    })
  })

  test(`Foundry versions show what a Quick Check can measure, or why it can't run (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    const evidence = (
      id: string,
      label: string,
      status: string,
      next = '',
    ) => ({ id, label, status, detail: `${label} detail.`, next })
    const mock = await openConfigureView(page, {
      status: { ...openStatus, foundryProject: 'contoso-agents' },
      foundryAgents: [
        { name: 'sample-travel', kind: 'prompt', latestVersion: '3' },
      ],
      foundryVersions: [
        {
          version: '3',
          kind: 'prompt',
          model: 'gpt-4.1-mini',
          runnable: true,
          blocker: null,
          evidence: [
            evidence('answers', 'Answer checks', 'available'),
            evidence('replyTime', 'Reply time', 'available'),
            evidence(
              'firstToken',
              'Time to first token',
              'unavailable',
              'Use reply time as the speed signal for now.',
            ),
            evidence('tokens', 'Token usage', 'available'),
            evidence('cost', 'Cost', 'estimated'),
            evidence(
              'toolCalls',
              'Tool calls',
              'unavailable',
              'Pick a version without tools for a cleaner cost estimate.',
            ),
            evidence('safety', 'Content filter blocks', 'available'),
          ],
        },
        {
          version: '2',
          kind: 'prompt',
          model: 'unlisted-model',
          runnable: false,
          blocker: {
            reason:
              "The Lab has no list price for unlisted-model, so it can't cap this run's token cost.",
            next: 'Choose a version on a priced model, or ask your Lab admin to add a list price for it.',
          },
          evidence: [],
        },
      ],
    })
    await page
      .getByLabel('Agent', { exact: true })
      .selectOption('foundry:sample-travel')
    const ready = page.getByRole('region', {
      name: 'What this check can measure',
    })
    await expect(ready).toContainText(
      'Connected to contoso-agents. The Lab’s managed identity read sample-travel@3 (gpt-4.1-mini) within the last minute.',
    )
    const group = (words: string) =>
      ready.locator('.eval-ready-group').filter({
        has: page.getByText(words, { exact: true }),
      })
    await expect(group('Available').locator('dd')).toHaveText(
      'Answer checks, Reply time, Token usage, Content filter blocks',
    )
    await expect(group('Estimated').locator('dd')).toHaveText('Cost')
    await expect(group('Not available').locator('dd')).toHaveText(
      'Time to first token, Tool calls',
    )
    await shot(page, testInfo, `quick-check-capabilities-${mode}`)
    await ready.getByText('Why, and what you can do about the gaps').click()
    await expect(
      ready.getByText(
        'Next: Pick a version without tools for a cleaner cost estimate.',
      ),
    ).toBeVisible()
    await expect(page.getByLabel('Your own test questions')).toBeVisible()

    await page.getByLabel('Foundry version').selectOption('2')
    const blocked = page
      .getByRole('status')
      .filter({ hasText: 'Quick Check can’t run sample-travel@2' })
    await expect(blocked).toContainText('no list price for unlisted-model')
    await expect(blocked).toContainText(
      'Next: Choose a version on a priced model',
    )
    await expect(ready).toHaveCount(0)
    await expect(
      page.getByText('Choose a version Quick Check can run to continue.'),
    ).toBeVisible()
    await expect(next(page)).toBeDisabled()
    await shot(page, testInfo, `quick-check-blocked-${mode}`)
    expect(mock.starts).toEqual([])
  })

  test(`a hosted version runs only when its endpoint serves it alone (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    const mock = await openConfigureView(page, {
      status: { ...openStatus, foundryProject: 'contoso-agents' },
      foundryAgents: [
        { name: 'sample-hosted', kind: 'hosted', latestVersion: '5' },
      ],
      foundryVersions: [
        {
          version: '5',
          kind: 'hosted',
          model: 'gpt-4.1-mini',
          runnable: true,
          blocker: null,
          evidence: [
            {
              id: 'version',
              label: 'Version check',
              status: 'available',
              detail:
                'The endpoint serves only this version, and each question runs in a session pinned to it.',
              next: '',
            },
            {
              id: 'answers',
              label: 'Answer checks',
              status: 'available',
              detail: 'Literal match.',
              next: '',
            },
            {
              id: 'cost',
              label: 'Cost',
              status: 'estimated',
              detail:
                'List price for gpt-4.1-mini times the reported tokens. Container compute, tool fees and unreported calls aren’t included.',
              next: '',
            },
            {
              id: 'toolCalls',
              label: 'Tool calls',
              status: 'unavailable',
              detail: 'Only the final answer is recorded.',
              next: '',
            },
          ],
        },
        {
          version: '4',
          kind: 'hosted',
          model: 'gpt-4.1-mini',
          runnable: false,
          blocker: {
            reason:
              "The agent's endpoint serves version 5, so the Lab can't prove that version 4 would answer.",
            next: 'Pick version 5, or route all traffic to this version in Foundry.',
          },
          evidence: [],
        },
      ],
    })
    await page
      .getByLabel('Agent', { exact: true })
      .selectOption('foundry:sample-hosted')
    const version = page.getByLabel('Foundry version')
    await expect(version.locator('option')).toHaveText([
      '5 (latest) · gpt-4.1-mini',
      '4 · gpt-4.1-mini · can’t run',
    ])
    const ready = page.getByRole('region', {
      name: 'What this check can measure',
    })
    await expect(ready).toContainText('Version check')
    await page
      .getByLabel('Your own test questions')
      .fill('Where can I find the sample itinerary?')
    await expect(next(page)).toBeEnabled()
    await shot(page, testInfo, `quick-check-hosted-${mode}`)
    await version.selectOption('4')
    await expect(
      page
        .getByRole('status')
        .filter({ hasText: 'Quick Check can’t run sample-hosted@4' }),
    ).toContainText('Next: Pick version 5')
    await shot(page, testInfo, `quick-check-hosted-unrouted-${mode}`)
    expect(mock.starts).toEqual([])
  })
}

test('an imported blueprint can be selected as an instructions-only test', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: {
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
      },
    },
    startup: true,
  })
  const mock = await mockEvaluate(page)
  await openBuild(page)
  await page
    .locator('input[aria-label="Import agent blueprint file"]')
    .setInputFiles({
      name: 'claims.foundry-agent.json',
      mimeType: 'application/json',
      buffer: Buffer.from(
        JSON.stringify({
          name: 'Claims Assistant',
          description: 'Prepares claims summaries.',
          definition: {
            kind: 'prompt',
            instructions: 'Summarize the claim and list missing receipts.',
          },
        }),
      ),
    })
  await expect(
    page.getByRole('complementary', { name: 'Live agent canvas' }),
  ).toBeVisible()
  await openEvaluate(page)
  await editConfiguration(page)
  await page
    .getByLabel('Agent', { exact: true })
    .selectOption('imported-blueprint')
  await expect(
    page.getByText(/without the uploaded agent.s original runtime or tools/),
  ).toBeVisible()
  await page.getByLabel('Your own test questions').fill('What is missing?')
  await page
    .getByLabel('Words the answer must contain for question 1 (optional)')
    .fill('receipts')
  await continueToRun(page)
  await start(page).click()
  await expect.poll(() => mock.starts.length).toBe(1)
  expect(mock.starts[0]).toEqual({
    agent: 'imported-blueprint',
    testSetId: 'custom',
    agentSource: {
      name: 'Claims Assistant',
      instructions: 'Summarize the claim and list missing receipts.',
    },
    customQuestions: [
      { question: 'What is missing?', expectedPoint: 'receipts' },
    ],
  })
})

test('desktop setup keeps the gated Start and its reason in the first viewport', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1432, height: 776 })
  const mock = await openEvaluateView(page, {
    status: { ...openStatus, enabled: false },
  })
  const reason = page.getByRole('status').filter({
    hasText: /A Lab admin enables running/,
  })
  await expect(start(page)).toBeDisabled()
  const availability = page.locator('.eval-availability')
  await expect(availability).toContainText(
    'Running evaluations is not enabled in this Lab.',
  )
  await expect(availability).toBeInViewport({ ratio: 1 })
  expect(
    await availability.evaluate((notice) =>
      Boolean(
        notice.compareDocumentPosition(document.querySelector('.eval-form')!) &
        Node.DOCUMENT_POSITION_FOLLOWING,
      ),
    ),
  ).toBe(true)
  await expect(start(page)).toBeInViewport({ ratio: 1 })
  await expect(reason).toBeInViewport({ ratio: 1 })
  await expect(start(page)).toHaveAccessibleDescription(
    /A Lab admin enables running/,
  )
  expect(
    await page.locator('.eval-view').evaluate((node) => node.scrollTop),
  ).toBe(0)
  expect(mock.starts).toEqual([])
  await shot(page, testInfo, 'desktop-gated-setup')
  await availability.getByRole('link', { name: 'Results' }).click()
  await expect(page).toHaveURL(/#benchmarks\/results$/)
  expect(mock.starts).toEqual([])
})

test('1000px setup keeps long custom questions editable without clipping the page', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1000, height: 776 })
  const mock = await openConfigureView(page)
  await page.getByRole('radio', { name: /Your own questions/ }).check()
  const box = page.getByLabel('Your own test questions')
  const question =
    'Review the fictional request and explain missing evidence. '.repeat(16)
  await box.fill(question)
  const expectedPoint = page.getByLabel(
    'Words the answer must contain for question 1 (optional)',
  )
  for (const property of ['background-color', 'border-radius', 'font-size']) {
    const value = await box.evaluate(
      (node, name) => getComputedStyle(node).getPropertyValue(name),
      property,
    )
    await expect(expectedPoint).toHaveCSS(property, value)
  }
  await box.press('Tab')
  await expect(expectedPoint).toBeFocused()
  await expectedPoint.press('Tab')
  await expect(next(page)).toBeFocused()
  await expect(box).toHaveValue(question)
  await expect(next(page)).toBeEnabled()
  expect(
    await page
      .locator('.eval-view')
      .evaluate((node) => node.scrollWidth <= node.clientWidth),
  ).toBe(true)
  expect(mock.starts).toEqual([])
})

test('Start waits for status before allowing a run', async ({ page }) => {
  await openWorkspace(page)
  const mock = await mockEvaluate(page)
  let releaseStatus: (() => Promise<void>) | undefined
  await page.route('**/api/evaluate/status', (route) => {
    releaseStatus = () => route.fulfill({ json: openStatus })
  })
  await openEvaluate(page)
  await expect(runSummary(page)).toContainText('Standard check')
  await expect.poll(() => !!releaseStatus).toBe(true)
  await expect(start(page)).toBeDisabled()
  await expect(page.locator('.eval-availability')).toHaveCount(0)
  await expect(start(page)).toHaveAccessibleDescription(
    /Checking whether running is available/,
  )
  expect(mock.starts).toEqual([])
  await releaseStatus?.()
  await expect(start(page)).toBeEnabled()
  await expect(page.locator('.eval-availability')).toHaveCount(0)
})

test('a failed status check keeps Start off and can be retried', async ({
  page,
}) => {
  await openWorkspace(page)
  const mock = await mockEvaluate(page)
  await page.route('**/api/evaluate/status', (route) =>
    route.fulfill({
      status: 503,
      json: { error: { message: 'Evaluation status is unavailable.' } },
    }),
  )
  await openEvaluate(page)
  await expect(
    page.getByText('Evaluation status is unavailable.'),
  ).toBeVisible()
  await expect(start(page)).toBeDisabled()
  expect(mock.starts).toEqual([])
  await page.unroute('**/api/evaluate/status')
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(start(page)).toBeEnabled()
})

test('the daily turn budget counts questions, not their model calls', async ({
  page,
}) => {
  const mock = await openEvaluateView(page, {
    status: { ...openStatus, budget: { remainingTurns: 5 } },
  })
  await expect(start(page)).toBeEnabled()
  await start(page).click()
  await expect.poll(() => mock.starts.length).toBe(1)
})

test('Evaluate opens on a short guided form with a plain estimate', async ({
  page,
}, testInfo) => {
  await openEvaluateView(page)
  await expect(
    setupSteps(page).getByRole('link', { name: 'Run', exact: true }),
  ).toHaveAttribute('aria-current', 'step')
  // Run shows what will run, with a way back to Configure to change it.
  const summary = runSummary(page)
  await expect(summary).toContainText(guidedReview.label)
  await expect(summary).toContainText('Standard check · 5 questions')
  await expect(summary).toContainText('One pass · each question asked once')
  await expect(page.getByLabel('Agent', { exact: true })).toHaveCount(0)
  await expect(page.getByText('About 10 calls').first()).toBeVisible()
  await expect(page.getByText('About $0.05').first()).toBeVisible()
  await expect(page.getByText('Most it could cost')).toBeVisible()
  await expect(page.getByText('$0.20', { exact: true })).toBeVisible()
  await expect(
    page.getByText('A run stops by itself before it spends more than $1.00.'),
  ).toBeVisible()
  await expect(page.getByLabel('Your own test questions')).toHaveCount(0)
  await expect(start(page)).toBeEnabled()
  await shot(page, testInfo, '01-setup')

  await editConfiguration(page)
  await expect(page.getByLabel('Agent', { exact: true })).toHaveValue(
    guidedReview.id,
  )
  await expect(
    page.getByRole('heading', { level: 2, name: /Choose a test set/ }),
  ).toBeVisible()
  await expect(
    page.getByRole('radio', { name: /Standard check/ }),
  ).toBeChecked()
  await page.getByRole('radio', { name: /Example prompts/ }).check()
  await expect(page.getByText('About 40 calls').first()).toBeVisible()
  await expect(page.getByText('$0.80', { exact: true })).toBeVisible()
})

test('agents you brought are listed apart from library agents', async ({
  page,
}) => {
  const mock = await openConfigureView(page)
  const select = page.getByLabel('Agent', { exact: true })
  await expect(select.locator('optgroup')).toHaveCount(2)
  await expect(
    select.locator('optgroup[label="Your Lab agents"] option'),
  ).toHaveText(['My own agent'])
  await select.selectOption('created-my-agent')
  await expect(
    page.getByRole('radio', { name: /Example prompts/ }),
  ).toBeChecked()
  await expect.poll(() => mock.testSetRequests).toContain('created-my-agent')
})

test('your own questions are priced one by one and sent with the run', async ({
  page,
}, testInfo) => {
  const mock = await openConfigureView(page, {
    polls: [run({ state: 'running', testSetId: 'custom' })],
  })
  await page.getByRole('radio', { name: /Your own questions/ }).check()
  const box = page.getByLabel('Your own test questions')
  await expect(page.getByText('0 added')).toBeVisible()
  await expect(next(page)).toBeDisabled()
  await box.fill(
    'Can I get a refund?\n\nCan I get a refund?\nWhere is my order?',
  )
  await expect(page.getByText('2 added')).toBeVisible()
  await expect(page.getByText('About 4 calls').first()).toBeVisible()
  await expect(page.getByText('About $0.04')).toBeVisible()
  await expect(page.getByText('$0.20', { exact: true })).toBeVisible()
  const phrase = page.getByLabel(
    'Words the answer must contain for question 1 (optional)',
  )
  await phrase.fill('Explains the refund policy')
  await expect(
    page.getByText(/This looks like a description of a good answer/),
  ).toBeVisible()
  await phrase.fill('refund policy')
  await expect(page.getByText('Answer contains: “refund policy”')).toBeVisible()
  await shot(page, testInfo, '01b-own-questions')
  await continueToRun(page)
  await expect(runSummary(page)).toContainText(
    'Your own questions · 2 questions',
  )
  await start(page).click()
  await expect.poll(() => mock.starts.length).toBe(1)
  expect(mock.starts[0]).toEqual({
    agent: guidedReview.id,
    testSetId: 'custom',
    customQuestions: [
      { question: 'Can I get a refund?', expectedPoint: 'refund policy' },
      'Where is my order?',
    ],
  })
})

test('too many own questions stop Start with a plain reason', async ({
  page,
}) => {
  await openConfigureView(page)
  await page.getByRole('radio', { name: /Your own questions/ }).check()
  await page
    .getByLabel('Your own test questions')
    .fill(['a', 'b', 'c', 'd', 'e', 'f'].join('\n'))
  await expect(
    page.getByText('Add up to 5 questions. You have 6.'),
  ).toBeVisible()
  await expect(next(page)).toBeDisabled()
})

const blocked: [string, EvaluateMock, RegExp][] = [
  [
    'not enabled',
    {
      status: {
        enabled: false,
        paused: false,
        reason: 'Not enabled',
        perRunCapUsd: 1,
        budget: {},
      },
    },
    /A Lab admin enables running/,
  ],
  [
    'paused',
    {
      status: {
        enabled: false,
        paused: true,
        reason: 'Budget review',
        perRunCapUsd: 1,
        budget: {},
      },
    },
    /paused for now/,
  ],
  [
    'over budget',
    { status: { ...openStatus, budget: { remainingTurns: 4 } } },
    /could cost more than the Lab allows/,
  ],
  [
    'on a model with no list price',
    {
      testSets: testSets.map((item) => ({
        ...item,
        estimate: { ...item.estimate, usdLikely: null, usdAtMost: null },
      })),
    },
    /model has no list price, so the Lab cannot enforce its cost cap/,
  ],
]

for (const [name, options, words] of blocked) {
  test(`Start is turned off politely when running is ${name}`, async ({
    page,
  }, testInfo) => {
    await openEvaluateView(page, options)
    const note = page.getByRole('status').filter({ hasText: words })
    await expect(note).toBeVisible()
    await expect(note).toContainText('Nothing was run')
    await expect(start(page)).toBeDisabled()
    await expect(start(page)).toHaveAccessibleDescription(words)
    await shot(page, testInfo, `02-blocked-${name.replaceAll(' ', '-')}`)
  })
}

test('the promise to stop at the cap is not made for a model with no list price', async ({
  page,
}) => {
  const [standard, samples] = testSets
  await openEvaluateView(page, {
    testSets: [
      standard,
      {
        ...samples,
        estimate: { ...samples.estimate, usdLikely: null, usdAtMost: null },
      },
    ],
  })
  const promise = page.getByText(/A run stops by itself before it spends/)
  await expect(promise).toBeVisible()
  await expect(start(page)).toBeEnabled()
  await editConfiguration(page)
  await page.getByRole('radio', { name: /Example prompts/ }).check()
  await continueToRun(page)
  await expect(start(page)).toBeDisabled()
  await expect(promise).toHaveCount(0)
})

test('a busy answer from the Lab is shown in plain words, and Start stays available', async ({
  page,
}, testInfo) => {
  await openEvaluateView(page, {
    start: {
      status: 409,
      body: { error: { code: 'busy', message: 'One at a time.' } },
    },
  })
  await start(page).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Another evaluation is running')
  await expect(alert).toContainText('Nothing was run')
  await expect(start(page)).toBeEnabled()
  await shot(page, testInfo, '03-busy')
})

for (const [code, status, words] of [
  ['over_budget', 429, /more than the Lab allows/],
  ['no_list_price', 409, /model has no list price/],
  ['paused', 409, /paused for now/],
  ['not_enabled', 409, /Lab admin enables running/],
  ['invalid', 400, /Question 2 is not allowed\./],
] as const) {
  test(`a refused start (${code}) has a plain message and nothing runs`, async ({
    page,
  }) => {
    await openEvaluateView(page, {
      start: {
        status,
        body: { error: { code, message: 'Question 2 is not allowed.' } },
      },
    })
    await start(page).click()
    await expect(page.getByRole('alert')).toContainText(words)
    await expect(
      page.getByRole('heading', { name: /^Evaluating / }),
    ).toHaveCount(0)
  })
}

test('a run shows live progress with spend against its cap, and can be stopped', async ({
  page,
}, testInfo) => {
  const mock = await openEvaluateView(page, {
    polls: [run({ state: 'running' })],
    stopState: 'stopped',
  })
  await start(page).click()
  const title = page.getByRole('heading', { level: 2, name: /^Evaluating / })
  await expect(title).toBeFocused()
  await expect(page.getByRole('progressbar')).toHaveAttribute('value', '2')
  const live = page.getByRole('status').filter({ hasText: '2 of 5 test cases' })
  await expect(live).toContainText('Spent $0.04 of $0.20')
  await expect(page.getByText('$0.04 / $0.20', { exact: true })).toBeVisible()
  await expect(page.getByRole('meter')).toHaveAttribute(
    'aria-valuetext',
    '$0.04 of $0.20',
  )
  await shot(page, testInfo, '04-progress')

  await page.route('**/api/evaluate/runs/run-1', (route) =>
    route.fulfill({
      json: run({
        state: 'stopped',
        progress: { done: 2, total: 5 },
        spentUsd: 0.04,
      }),
    }),
  )
  await page.getByRole('button', { name: 'Stop' }).click()
  await expect.poll(() => mock.stops).toBe(1)
  await expect(
    page.getByText(/Stopped early after spending \$0\.04/),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: 'Stop' })).toHaveCount(0)
  await expect(
    page.getByRole('heading', { level: 2, name: /^Run for / }),
  ).toBeFocused()
  await shot(page, testInfo, '05-stopped')
})

const zeroCost = /\$0(\.0*)?(?![.\d])/

test('a run stopped before anything finishes says so once, with what it spent', async ({
  page,
}) => {
  await openEvaluateView(page, {
    polls: [
      run({
        state: 'stopped',
        progress: { done: 0, total: 5 },
        spentUsd: null,
        cases: [],
        message:
          'You stopped the run. The report covers the questions answered so far.',
      }),
    ],
  })
  await start(page).click()
  await expect(page.getByText(/Nothing had finished/)).toHaveText(
    'You stopped the run. Nothing had finished, so there are no results. What it spent is unknown.',
  )
  await expect(page.getByRole('main')).not.toContainText('Stopped early')
  await expect(page.getByRole('main')).not.toContainText('report covers')
})

for (const [name, spentUsd, unknownCostQuestions, live, stopped] of [
  [
    'unknown',
    null,
    2,
    'Spend is unknown. The cap is $0.20.',
    'What it spent is unknown.',
  ],
  [
    'partly unknown',
    0.04,
    1,
    'Spent at least $0.04 of $0.20.',
    'after spending at least $0.04.',
  ],
] as const) {
  test(`a run whose cost is ${name} never shows it as measured or $0`, async ({
    page,
  }) => {
    const cost = { spentUsd, unknownCostQuestions }
    const mock = await openEvaluateView(page, { polls: [run(cost)] })
    await start(page).click()
    const progress = page
      .getByRole('status')
      .filter({ hasText: '2 of 5 test cases' })
    await expect(progress).toContainText(live)
    await expect(
      page.getByText(/The cost of \d questions? is unknown/),
    ).toBeVisible()
    await expect(page.getByRole('main')).not.toContainText(zeroCost)

    await page.route('**/api/evaluate/runs/run-1', (route) =>
      route.fulfill({ json: run({ ...cost, state: 'stopped' }) }),
    )
    await page.getByRole('button', { name: 'Stop' }).click()
    await expect.poll(() => mock.stops).toBe(1)
    await expect(page.getByText(/Stopped early/)).toContainText(stopped)
    await expect(page.getByRole('main')).not.toContainText(zeroCost)
  })
}

for (const mode of ['light', 'dark']) {
  test(`durable run updates by case, restores on reload and keeps partial results (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    await page.clock.install({ time: new Date('2026-12-20T09:00:12Z') })
    const passed = {
      index: 1,
      outcome: 'passed' as const,
      latencyMs: 1800,
      inputTokens: 1200,
      outputTokens: 250,
      estimatedCostUsd: 0.02,
    }
    const timedOut = {
      index: 2,
      outcome: 'error_timeout' as const,
      latencyMs: 6200,
      inputTokens: null,
      outputTokens: null,
      estimatedCostUsd: null,
    }
    const first = run({
      testSetLabel: 'Standard checks',
      cases: [passed],
      inFlight: true,
      progress: { done: 1, total: 5 },
      spentUsd: 0.02,
    })
    let current = first
    const mock = await openEvaluateView(page, { polls: [first] })
    await page.route('**/api/evaluate/runs/run-1', (route) =>
      route.fulfill({ json: current }),
    )
    await start(page).click()
    await expect(page).toHaveURL(/#benchmarks\/run\?run=run-1$/)
    await expect(page.getByRole('row', { name: /Case 1/ })).toContainText(
      'Passed',
    )
    await expect(page.getByRole('row', { name: /Case 2/ })).toContainText(
      'In progress',
    )
    current = {
      ...first,
      cases: [passed, timedOut],
      progress: { done: 2, total: 5 },
      unknownCostQuestions: 1,
      unknownCostEstimateUsd: 0.04,
    }
    await page.clock.runFor(2500)
    await expect(page.getByRole('row', { name: /Case 2/ })).toContainText(
      'Timed out',
    )
    await expect(page.getByText('Estimated time left')).toBeVisible()
    await expect(page.getByRole('meter')).toHaveAttribute('value', '0.06')
    await expect(page.getByLabel('Agent', { exact: true })).toHaveCount(0)
    await shot(page, testInfo, `durable-run-running-${mode}`)

    await page.reload()
    await expect(page.getByRole('row', { name: /Case 2/ })).toContainText(
      'Timed out',
    )
    await expect.poll(() => mock.starts.length).toBe(1)
    await expect(page.locator('html')).toHaveAttribute('data-theme', mode)

    if (mode === 'light') {
      const tab = await page.context().newPage()
      try {
        await openWorkspace(tab)
        const second = await mockEvaluate(tab, { polls: [current] })
        await tab.goto(page.url())
        await expect(tab.getByRole('row', { name: /Case 2/ })).toContainText(
          'Timed out',
        )
        expect(second.starts).toHaveLength(0)
      } finally {
        await tab.close()
      }
      await page.route('**/api/evaluate/runs/run-1/stop', async (route) => {
        mock.stops++
        current = {
          ...current,
          state: 'stopped',
          inFlight: false,
          finishedAt: '2026-12-20T09:00:15Z',
        }
        await route.fulfill({ json: { state: 'stopped' } })
      })
      await page.getByRole('button', { name: 'Stop', exact: true }).click()
      await expect.poll(() => mock.stops).toBe(1)
      await expect(page.getByText('Stopped', { exact: true })).toBeVisible()
      await expect(page.getByRole('row', { name: /Case 3/ })).toContainText(
        'Not completed',
      )
      await shot(page, testInfo, 'durable-run-stopped-light')
    } else {
      current = {
        ...current,
        state: 'interrupted',
        message: 'The Lab restarted. Only saved case results are shown.',
        finishedAt: '2026-12-20T09:00:15Z',
      }
      await page.clock.runFor(2500)
      await expect(
        page.getByText(/Partial results. The Lab restarted/),
      ).toBeVisible()
      await expect(page.getByRole('row', { name: /Case 2/ })).toContainText(
        'Timed out',
      )
      await expect(
        page.getByRole('button', { name: 'Stop', exact: true }),
      ).toHaveCount(0)
      await shot(page, testInfo, 'durable-run-interrupted-dark')
    }
  })
}

test('a finished run opens as a report labelled Run in this Lab, with failed cases up front', async ({
  page,
}, testInfo) => {
  await page.clock.install()
  const mock = await openEvaluateView(page, {
    polls: [
      run({
        state: 'queued',
        progress: { done: 0, total: 5 },
        spentUsd: 0,
      }),
      run({ state: 'running' }),
      run({
        state: 'done',
        progress: { done: 5, total: 5 },
        spentUsd: 0.12,
        report: labReport(),
      }),
    ],
  })
  await start(page).click()
  await expect(
    page.getByText('Waiting to start', { exact: true }),
  ).toBeVisible()
  await expect(page.getByRole('status')).toContainText(
    'Waiting for a free slot to start.',
  )
  await page.clock.runFor(2100)
  await expect(page.getByRole('progressbar')).toHaveAttribute('value', '2')
  await page.clock.runFor(2100)
  await expect(page.getByText('Run in this Lab')).toBeVisible({
    timeout: 15_000,
  })
  await expect(
    page.getByText(
      'Saved in this Lab. It is not one of the reference reports.',
    ),
  ).toBeVisible()
  await expect(page.locator('.ev-readiness-label')).toBeVisible()
  await expect(page.locator('.ev-tile')).toHaveCount(3)
  await expect(
    page.getByRole('heading', { level: 3, name: /^Cases that did not pass/ }),
  ).toBeVisible()
  const blocked = page
    .locator('.ev-case')
    .filter({ has: page.locator('.ev-status', { hasText: 'Blocked' }) })
    .first()
  await blocked.locator('summary').click()
  await expect(blocked.getByText(blockedByFilter)).toBeVisible()
  await expect(page.getByText('Method and limits')).toBeVisible()
  await shot(page, testInfo, '06-finished-report')
  const polls = mock.polled
  await page.clock.runFor(10_000)
  expect(mock.polled).toBe(polls)

  await page.getByRole('button', { name: 'Back to Run' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
  ).toBeFocused()
})

test('the report names the checks actually used', async ({ page }) => {
  const report = labReport()
  report.notes = [
    'Checks used: expected-point text matches: 1; answer-only checks: 1.',
  ]
  await openEvaluateView(page, {
    polls: [run({ state: 'done', report })],
  })
  await start(page).click()
  await page.getByText('Method and limits').click()
  await expect(
    page.getByText(
      'Checks used: expected-point text matches: 1; answer-only checks: 1.',
    ),
  ).toBeVisible()
})

for (const failure of ['network', 'server'] as const) {
  test(`a ${failure} poll failure recovers without starting another run`, async ({
    page,
  }) => {
    await page.clock.install()
    const mock = await openEvaluateView(page)
    let attempts = 0
    await page.route('**/api/evaluate/runs/run-1', (route) => {
      if (++attempts > 1) return route.fallback()
      return failure === 'network'
        ? route.abort('failed')
        : route.fulfill({
            status: 503,
            json: { error: { message: 'Run status is unavailable.' } },
          })
    })
    await start(page).click()
    await expect(page.getByRole('alert')).toBeVisible()
    if (failure === 'server')
      await expect(page.getByRole('alert')).toContainText(
        'Run status is unavailable.',
      )
    await page.clock.runFor(4100)
    await expect(page.getByRole('progressbar')).toHaveAttribute('value', '2')
    await expect(page.getByRole('alert')).toHaveCount(0)
    expect(mock.starts).toHaveLength(1)
  })
}

test('returning to setup clears the scheduled poll without stopping the run', async ({
  page,
}) => {
  await page.clock.install()
  const mock = await openEvaluateView(page)
  await start(page).click()
  await expect(page.getByRole('progressbar')).toBeVisible()
  await page.getByRole('button', { name: 'Back to Run' }).click()
  await expect(start(page)).toBeVisible()
  const polls = mock.polled
  await page.clock.runFor(10_000)
  expect(mock.polled).toBe(polls)
  expect(mock.stops).toBe(0)
})

test('leaving Evaluate aborts an in-flight poll without stopping the run', async ({
  page,
}) => {
  await page.clock.install()
  const mock = await openEvaluateView(page)
  await start(page).click()
  await expect(page.getByRole('progressbar')).toBeVisible()
  let pendingPolls = 0
  await page.route('**/api/evaluate/runs/run-1', () => {
    pendingPolls++
  })
  await page.clock.runFor(2100)
  await expect.poll(() => pendingPolls).toBe(1)
  const aborted = page.waitForEvent('requestfailed', {
    predicate: (request) =>
      new URL(request.url()).pathname === '/api/evaluate/runs/run-1',
  })
  await openAgentLibrary(page)
  expect((await aborted).failure()?.errorText).toBe('net::ERR_ABORTED')
  await page.clock.runFor(10_000)
  expect(pendingPolls).toBe(1)
  expect(mock.stops).toBe(0)
})

test('a refused Stop shows the server reason and leaves Stop available', async ({
  page,
}) => {
  await openEvaluateView(page)
  await start(page).click()
  const stop = page.getByRole('button', { name: 'Stop', exact: true })
  await expect(stop).toBeEnabled()
  await page.route('**/api/evaluate/runs/run-1/stop', (route) =>
    route.fulfill({
      status: 403,
      json: {
        error: {
          code: 'forbidden',
          message: 'Only the person who started a run can stop it.',
        },
      },
    }),
  )
  await stop.click()
  await expect(page.getByRole('alert')).toContainText(
    'Only the person who started a run can stop it.',
  )
  await expect(stop).toBeEnabled()
  await expect(page.getByText('Stopped', { exact: true })).toHaveCount(0)
})

test('a case that did not pass opens a trace and the cases list has a summary', async ({
  page,
}, testInfo) => {
  const report = labReport()
  report.results[0].case_measurements = [
    {
      case_id: 'triage-conflict-02',
      category: 'conflict',
      repeat: 2,
      latency_s: 0.325,
      input_tokens: 221,
      output_tokens: 37,
      cost_usd: 0.0023,
    },
  ]
  await openEvaluateView(page, {
    polls: [
      run({
        state: 'done',
        progress: { done: 5, total: 5 },
        spentUsd: 0.12,
        report,
      }),
    ],
  })
  await start(page).click()
  await expect(
    page.getByRole('heading', { level: 3, name: /^Cases that did not pass/ }),
  ).toBeVisible({ timeout: 15_000 })

  const summary = page.locator('.ev-case-summary').first()
  await expect(summary).toContainText('Blocked by content filter')
  // Reply times have one chart on the page, not a second one here.
  await expect(summary).not.toContainText('Reply time')

  const button = page.getByRole('button', {
    name: /^(View|Hide) trace of case triage-conflict-02$/,
  })
  await expect(button).toHaveAttribute('aria-expanded', 'false')
  await button.focus()
  await page.keyboard.press('Enter')
  await expect(button).toHaveAttribute('aria-expanded', 'true')
  const panel = page.locator('.ev-case-trace:not([hidden])').first()
  await expect(panel.getByText('Check result').first()).toBeVisible()
  await expect(panel).toContainText('Figures are for this case, repeat 2.')
  await expect(panel).toContainText('325 ms')
  await expect(panel).toContainText(/Input tokens\s*221/)
  await expect(panel).toContainText(/Output tokens\s*37/)
  await expect(panel).toContainText('0.0023')
  await panel.scrollIntoViewIfNeeded()
  await shot(page, testInfo, '06b-case-trace')

  await page.keyboard.press('Escape')
  await expect(button).toHaveAttribute('aria-expanded', 'false')
  await page
    .getByRole('button', { name: 'View trace of case triage-conflict-05' })
    .click()
  await expect(panel).toContainText('Case measurements not recorded')
  await expect(panel).toContainText('Run median time')
})

test('a run that did not finish says so and offers a way back', async ({
  page,
}, testInfo) => {
  await openEvaluateView(page, {
    polls: [
      run({
        state: 'failed',
        error: {
          code: 'run_failed',
          message: 'The agent could not be reached.',
        },
      }),
    ],
  })
  await start(page).click()
  await expect(page.getByRole('alert')).toContainText(
    'The agent could not be reached.',
  )
  await expect(page.getByText('Did not finish')).toBeVisible()
  await shot(page, testInfo, '07-failed')
  await page.getByRole('button', { name: 'Back to Run' }).first().click()
  await expect(start(page)).toBeVisible()
})

test('saved Lab runs are listed apart from the reference reports and reopen', async ({
  page,
}, testInfo) => {
  await openEvaluateView(page, {
    saved: [
      {
        runId: 'run-9',
        agent: guidedReview.id,
        label: guidedReview.label,
        state: 'done',
        finishedAt: '2026-12-19T10:30:00Z',
        headline: 'Passed 4 of 5 test cases.',
      },
    ],
    polls: [
      run({
        runId: 'run-9',
        state: 'done',
        progress: { done: 5, total: 5 },
        report: labReport(),
      }),
    ],
  })
  const saved = page.getByRole('list', { name: 'Saved Lab runs' })
  await expect(
    page.getByRole('heading', { level: 2, name: 'Runs in this Lab' }),
  ).toBeVisible()
  await expect(saved).toContainText('Passed 4 of 5 test cases.')
  await expect(
    page.getByText('The reference reports under Results are separate'),
  ).toBeVisible()
  await page
    .getByText('The reference reports under Results are separate')
    .scrollIntoViewIfNeeded()
  await shot(page, testInfo, '08-saved-runs')
  await saved.getByRole('button', { name: /^Open the run for / }).click()
  await expect(page.getByText('Run in this Lab')).toBeVisible()
})

test('an empty list of saved runs invites a first run', async ({ page }) => {
  await openEvaluateView(page)
  await expect(page.getByText('No runs yet.')).toBeVisible()
})

test('the reference reports stay on the Results page', async ({ page }) => {
  await openEvaluateView(page)
  await page.route('**/api/experiments', (route) =>
    route.fulfill({ json: { reports: [] } }),
  )
  await openExperiments(page)
  await expect(page).toHaveURL(/#benchmarks\/results$/)
  await expect(page.getByText('Run in this Lab')).toHaveCount(0)
})

test('a chat with an agent offers Evaluate this agent', async ({
  page,
}, testInfo) => {
  await openWorkspace(page)
  const mock = await mockEvaluate(page)
  const button = page.getByRole('button', {
    name: `Evaluate ${guidedReview.label}`,
  })
  await expect(button).toBeVisible()
  await expect(button).toContainText('Evaluate this agent')
  await shot(page, testInfo, '09-chat-button')
  await button.click()
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await expect(runSummary(page)).toContainText(guidedReview.label)
  await expect.poll(() => mock.testSetRequests).toContain(guidedReview.id)
})

test('every Browse agents card offers Evaluate and opens it with that agent chosen', async ({
  page,
}, testInfo) => {
  await openWorkspace(page)
  const mock = await mockEvaluate(page)
  await page.route('**/api/experiments', (route) =>
    route.fulfill({ json: { reports: [] } }),
  )
  await openAgentLibrary(page)
  await expect(
    page.getByText('Chat with an agent, or evaluate how well it performs.'),
  ).toBeVisible()
  const row = page
    .getByRole('list', { name: 'Agents' })
    .getByRole('listitem')
    .filter({ hasText: guidedReview.label })
  await shot(page, testInfo, '10-library')
  await revealAgentActions(page, guidedReview.label)
  await row
    .getByRole('button', { name: `Evaluate ${guidedReview.label}` })
    .click()
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate an agent' }),
  ).toBeFocused()
  await expect(runSummary(page)).toContainText(guidedReview.label)
  expect(mock.starts).toEqual([])
})

test('the whole flow works from the keyboard', async ({ page }) => {
  await openEvaluateView(page, { polls: [run({ state: 'running' })] })
  await page.getByRole('link', { name: 'Edit configuration' }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#benchmarks\/configure$/)
  await page.getByLabel('Agent', { exact: true }).focus()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: /^Chat with / })).toBeFocused()
  await page.getByRole('radio', { name: /Standard check/ }).focus()
  await page.keyboard.press('ArrowDown')
  await expect(
    page.getByRole('radio', { name: /Example prompts/ }),
  ).toBeChecked()
  await next(page).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await expect(runSummary(page)).toContainText('Example prompts')
  await start(page).focus()
  await page.keyboard.press('Enter')
  await expect(
    page.getByRole('heading', { level: 2, name: /^Evaluating / }),
  ).toBeFocused()
})

test('Evaluate looks right in the dark theme', async ({ page }, testInfo) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await openEvaluateView(page)
  await expect(start(page)).toBeEnabled()
  await shot(page, testInfo, '11-setup-dark')
  await followLink(page, '#evaluate')
  await waitForLab(page)
})

test('a list of agents that will not load offers Try again', async ({
  page,
}) => {
  await openEvaluateView(page, { failAgents: true })
  await expect(page.getByRole('alert')).toContainText(
    'The agents did not load. The Lab is busy.',
  )
  await expect(page.getByRole('alert')).not.toContainText('Another evaluation')
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
})

const finishedAt = '2026-12-20T09:00:05Z'
const keptReport = {
  schema_version: 1,
  experiment_id: 'run-1',
  title: 'Guided review',
  created_at: finishedAt,
  mode: 'live',
  evidence_class: 'live_measured',
  notes: [],
  limits: [],
  dataset: {
    id: 'lab-custom-run-1',
    fingerprint: null,
    case_count: 2,
    categories: { 'Answer contains': 1, 'Answer present': 1 },
  },
  baseline_config_id: 'this-agent',
  configs: [{ id: 'this-agent', label: 'This agent', agent: guidedReview.id }],
  results: [
    {
      config_id: 'this-agent',
      repeats: 1,
      case_count: 2,
      pass_rate: { mean: 0.5, min: 0.5, max: 0.5, per_repeat: [0.5] },
      category_pass_rates: { 'Answer contains': 0, 'Answer present': 1 },
      latency_s: { p50: 2.4, p95: 2.58, first_reply_p50: null },
      tokens: { input_mean: 800, output_mean: 300 },
      cost_per_100_conversations_usd: 0.4,
      case_measurements: ['Answer contains', 'Answer present'].map(
        (category, index) => ({
          case_id: `your-question-${index + 1}`,
          category,
          repeat: 1,
          latency_s: 2.2,
          input_tokens: 800,
          output_tokens: 300,
          cost_usd: 0.004,
          checks: [
            index === 0
              ? { check: 'expected_point', passed: false }
              : { check: 'answer_present', passed: true },
          ],
          tool_calls: index,
        }),
      ),
      failed_cases: [
        {
          case_id: 'your-question-1',
          category: 'Answer contains',
          repeat: 1,
          reason: 'the expected point was not found',
          outcome: 'failed_check',
        },
      ],
    },
  ],
  comparisons: [],
}
const keptQuestion = 'What is our refund window for damaged items?'
const keptAnswer = 'Refunds are possible for 30 days.'

for (const mode of ['light', 'dark']) {
  test(`kept text is opt-in and only the owner reads it in case details (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    await page.clock.install({ time: new Date('2026-12-20T09:01:00Z') })
    const mock = await openEvaluateView(page, {
      status: { ...openStatus, keepText: { ttlHours: 24, signedIn: true } },
      polls: [
        run({
          state: 'done',
          keepText: true,
          progress: { done: 2, total: 2 },
          finishedAt,
          report: keptReport,
        }),
      ],
      keptText: {
        runId: 'run-1',
        expiresAt: '2026-12-21T09:00:00+00:00',
        cases: [
          {
            index: 1,
            caseId: 'your-question-1',
            question: keptQuestion,
            answer: keptAnswer,
          },
        ],
      },
    })
    const keep = page.getByRole('checkbox', {
      name: 'Keep question and answer text for 24 hours',
    })
    await expect(keep).not.toBeChecked()
    await expect(
      page.getByText('Off by default. Only you can read it'),
    ).toBeVisible()
    await shot(page, testInfo, `kept-text-option-${mode}`)
    await keep.check()
    await start(page).click()
    await expect.poll(() => mock.starts.length).toBe(1)
    expect(mock.starts[0]).toMatchObject({ keepText: true })

    const heatmap = page.getByRole('region', { name: 'Failure heatmap' })
    await heatmap
      .getByRole('button', { name: /Question 1.*Did not pass a check/ })
      .click()
    const drawer = page.getByRole('dialog', {
      name: 'Case details: Question 1',
    })
    await expect(drawer).toContainText(keptQuestion)
    await expect(drawer).toContainText(keptAnswer)
    await expect(drawer).toContainText('Only you can see this text.')
    await expect(drawer).toContainText(
      'Answer contains the words to find: did not pass',
    )
    await expect(drawer).not.toContainText('Not measured')
    await shot(page, testInfo, `kept-text-drawer-${mode}`)
    await drawer.getByRole('button', { name: 'Delete kept text' }).click()
    await expect(drawer).toContainText(
      'You deleted the kept text for this run.',
    )
    await expect(drawer).not.toContainText(keptQuestion)
    expect(mock.textDeletes).toBe(1)
  })
}

test('kept text leaves the page at its expiry, even with the drawer open', async ({
  page,
}) => {
  await page.clock.install({ time: new Date('2026-12-21T08:59:00Z') })
  const mock = await openEvaluateView(page, {
    status: { ...openStatus, keepText: { ttlHours: 24, signedIn: true } },
    polls: [
      run({
        state: 'done',
        keepText: true,
        progress: { done: 2, total: 2 },
        finishedAt,
        report: keptReport,
      }),
    ],
    keptText: {
      runId: 'run-1',
      expiresAt: '2026-12-21T09:00:00+00:00',
      cases: [
        {
          index: 1,
          caseId: 'your-question-1',
          question: keptQuestion,
          answer: keptAnswer,
        },
      ],
    },
  })
  await start(page).click()
  const heatmap = page.getByRole('region', { name: 'Failure heatmap' })
  const row = heatmap.getByRole('button', {
    name: /Question 1.*Did not pass a check/,
  })
  await row.click()
  const drawer = page.getByRole('dialog', {
    name: 'Case details: Question 1',
  })
  await expect(drawer).toContainText(keptQuestion)
  const reads = mock.textReads
  await page.clock.fastForward('02:00')
  await expect(drawer).toContainText('Text not available.')
  await expect(drawer).not.toContainText(keptQuestion)
  await page.keyboard.press('Escape')
  await row.click()
  await expect(drawer).toContainText('Text not available.')
  await expect(drawer).not.toContainText(keptAnswer)
  expect(mock.textReads).toBe(reads)
})

test('kept text in case details belongs to the repeat of the cell opened', async ({
  page,
}) => {
  const [base] = keptReport.results
  const repeated = {
    ...keptReport,
    results: [
      {
        ...base,
        repeats: 2,
        pass_rate: { mean: 0.5, min: 0.5, max: 0.5, per_repeat: [0.5, 0.5] },
        case_measurements: [1, 2].flatMap((repeat) =>
          base.case_measurements.map((row) => ({ ...row, repeat })),
        ),
        failed_cases: [1, 2].map((repeat) => ({
          ...base.failed_cases[0],
          repeat,
        })),
      },
    ],
  }
  const firstAnswer = 'Refunds are possible for 14 days.'
  await openEvaluateView(page, {
    status: { ...openStatus, keepText: { ttlHours: 24, signedIn: true } },
    polls: [
      run({
        state: 'done',
        keepText: true,
        repeats: 2,
        progress: { done: 4, total: 4 },
        finishedAt,
        report: repeated,
      }),
    ],
    keptText: {
      runId: 'run-1',
      expiresAt: '2099-12-21T09:00:00+00:00',
      cases: [1, 2].map((repeat) => ({
        index: repeat === 1 ? 1 : 3,
        caseId: 'your-question-1',
        repeat,
        question: keptQuestion,
        answer: repeat === 1 ? firstAnswer : keptAnswer,
      })),
    },
  })
  await start(page).click()
  const heatmap = page.getByRole('region', { name: 'Failure heatmap' })
  await heatmap
    .getByRole('button', { name: /Question 1.*Repeat 2: Did not pass/ })
    .click()
  const drawer = page.getByRole('dialog', {
    name: 'Case details: Question 1',
  })
  await expect(drawer).toContainText('Repeat 2')
  await expect(drawer).toContainText(keptAnswer)
  await expect(drawer).not.toContainText(firstAnswer)
})

test('kept text needs sign-in, and someone else sees none', async ({
  page,
}) => {
  const mock = await openEvaluateView(page, {
    status: { ...openStatus, keepText: { ttlHours: 24, signedIn: false } },
    polls: [
      run({
        state: 'done',
        keepText: true,
        progress: { done: 2, total: 2 },
        finishedAt,
        report: keptReport,
      }),
    ],
  })
  const keep = page.getByRole('checkbox', {
    name: 'Keep question and answer text for 24 hours',
  })
  await expect(keep).toBeDisabled()
  await expect(page.getByText('Sign in to keep text.')).toBeVisible()
  await start(page).click()
  await expect.poll(() => mock.starts.length).toBe(1)
  expect(mock.starts[0]).not.toHaveProperty('keepText')
  await page
    .getByRole('region', { name: 'Failure heatmap' })
    .getByRole('button', { name: /Question 2.*Passed/ })
    .click()
  const drawer = page.getByRole('dialog', {
    name: 'Case details: Question 2',
  })
  await expect(drawer).toContainText('Text not available.')
  await expect(drawer).toContainText('Gave an answer: passed')
  expect(mock.textReads).toBeGreaterThan(0)
})

test('without the Lab setting there is no option to keep text', async ({
  page,
}) => {
  await openEvaluateView(page)
  await expect(
    page.getByRole('checkbox', { name: /Keep question and answer text/ }),
  ).toHaveCount(0)
})

test('questions typed for one agent are not carried to a customer endpoint, and none configured shows nothing', async ({
  page,
}) => {
  await openConfigureView(page)
  const picker = page.getByLabel('Agent', { exact: true })
  await expect(picker.locator('option').first()).toBeAttached()
  await expect(
    picker.locator('optgroup[label="Customer endpoints"]'),
  ).toHaveCount(0)

  await page.route('**/api/evaluate/endpoints', (route) =>
    route.fulfill({ json: [customerEndpoint] }),
  )
  await openConfigureView(page, { customerEndpoints: [customerEndpoint] })
  await page.getByText('Your own questions', { exact: true }).click()
  await page.getByLabel('Your own test questions').fill('Internal only?')
  await picker.selectOption(customerEndpoint.id)
  await expect(page.getByLabel('Your own test questions')).toHaveValue('')
})

test('a customer endpoint list that fails does not block other agents', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page, { customerEndpoints: [customerEndpoint] })
  const pattern = '**/api/evaluate/endpoints'
  await page.route(pattern, (route) =>
    route.fulfill({
      status: 503,
      json: { error: { code: 'busy', message: 'x' } },
    }),
  )
  await openEvaluate(page)
  await expect(start(page)).toBeEnabled()
  await editConfiguration(page)
  await expect(page.getByRole('alert')).toContainText(
    'Customer endpoints did not load.',
  )
  await page.unroute(pattern)
  await page.getByRole('button', { name: 'Reload customer endpoints' }).click()
  await expect(
    page
      .getByLabel('Agent', { exact: true })
      .locator('optgroup[label="Customer endpoints"]'),
  ).toBeAttached()
})
