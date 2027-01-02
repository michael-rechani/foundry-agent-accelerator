import { expect, test, type Page } from '@playwright/test'
import { docsScreenshot, guidedReview, screenshot } from './fixtures'
import { openWorkspace, send } from './helpers/chat-lab'
import { comparisons, mockComparisons } from './helpers/compare-api'
import { mockEvaluate, openStatus, run } from './helpers/evaluate-api'
import { creationCapability } from './helpers/lab-config'
import { mockSuites, savedSuite } from './helpers/suites-api'
import {
  benchmarkNav,
  benchmarkPage,
  followLink,
  landingActions,
  openBenchmarks,
  openChat,
  openSection,
  openSetupStep,
  revealAgentActions,
  setupSteps,
  workspaceNav,
} from './helpers/navigation'

test.use({ storageState: { cookies: [], origins: [] } })

const version = { version: '2', kind: 'prompt', model: 'gpt-4.1' }
const discovered = {
  foundryAgents: [
    { name: 'support-agent', kind: 'prompt', latestVersion: '3' },
  ],
  foundryVersions: [{ ...version, version: '3' }, version],
}
const target = 'support-agent@2'
const shownTarget = 'support-agent v2'
const quickCheckId = 'foundry-quick-check'
const finishedAt = '2026-12-20T09:00:05Z'
const quickCheck = {
  agent: `foundry:${target}`,
  testSetId: 'custom',
  state: 'done' as const,
  progress: { done: 2, total: 2 },
  spentUsd: 0.008,
  capUsd: 1,
  finishedAt,
  report: {
    schema_version: 1,
    experiment_id: 'run-1',
    title: `${target}: Quick Check — indicative`,
    created_at: finishedAt,
    mode: 'live',
    evidence_class: 'live_measured',
    notes: [
      'Checks used: answer contains (literal text): 1; answer present: 1.',
    ],
    limits: [
      'Expected points use case-insensitive literal text matches, not a check of meaning or correctness.',
    ],
    dataset: {
      id: 'lab-custom-run-1',
      fingerprint: null,
      case_count: 2,
      categories: { 'Answer contains': 1, 'Answer present': 1 },
    },
    baseline_config_id: quickCheckId,
    configs: [
      { id: quickCheckId, label: target, agent: target, model: version.model },
    ],
    results: [
      {
        config_id: quickCheckId,
        scoring_mode: 'quick_check',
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
            latency_s: index === 0 ? 2.2 : 2.6,
            input_tokens: 800,
            output_tokens: 300,
            cost_usd: 0.004,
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
  },
}
const quickCheckResult = run(quickCheck)
const linkId = 'linked-0123456789abcdef01234567'
const chatCandidate = { id: linkId, label: shownTarget, canAutoRoute: true }
const passedCheck = run({
  ...quickCheck,
  chatCandidate,
  cases: [1, 2].map((index) => ({
    index,
    outcome: 'passed',
    latencyMs: 2400,
    inputTokens: 800,
    outputTokens: 300,
    estimatedCostUsd: 0.004,
  })),
  report: {
    ...quickCheck.report,
    results: [
      {
        ...quickCheck.report.results[0],
        pass_rate: { mean: 1, min: 1, max: 1, per_repeat: [1] },
        category_pass_rates: { 'Answer contains': 1, 'Answer present': 1 },
        failed_cases: [],
      },
    ],
  },
})
const availability = {
  enabled_agent_ids: [guidedReview.id],
  storage_available: true,
  can_manage: true,
  requires_operator_key: false,
}
const link = {
  id: linkId,
  label: shownTarget,
  category: 'Linked from Foundry',
  description: 'A linked support agent.',
  agent: target,
  agent_kind: 'prompt' as const,
  foundry_target: quickCheck.agent,
  tools: {},
  prompts: [],
  can_auto_route: true,
  include_in_auto_route: true,
}

test('Add to Chat on a saved check uses the operator key once and sends only explicit routing consent', async ({
  page,
}, testInfo) => {
  const settings = { ...availability, requires_operator_key: true }
  const state = await openWorkspace(page, {
    config: {
      lab_evaluations: { enabled: true },
      agent_creation: creationCapability({ disabled: true }),
      agent_availability: settings,
    },
  })
  await mockEvaluate(page, { ...discovered, polls: [passedCheck] })
  await send(page, 'Keep this existing chat')
  await followLink(page, '#benchmarks/run?run=run-1')
  const action = page.getByRole('group', { name: 'Add to Chat' })
  const add = action.getByRole('button', { name: `Add ${shownTarget} to Chat` })
  const key = action.getByLabel('Operator key for Chat availability')
  const optIn = action.getByRole('checkbox', { name: /Include in Auto-Route/ })
  await expect(key).toHaveAttribute('type', 'password')
  await expect(action).toContainText('real actions')
  await expect(optIn).not.toBeChecked()
  await page.emulateMedia({ colorScheme: 'dark' })
  await screenshot(page, testInfo, 'operator-add-to-chat.png')
  const writes: unknown[] = []
  const errors = [
    [403, 'operator_key_required', 'Only an authorized Lab operator'],
    [409, 'quick_check_required', 'Run a new Quick Check'],
    [
      409,
      'foundry_version_unavailable',
      'could not verify the tested Foundry version',
    ],
    [409, 'not_a_specialist', 'Only standalone specialists'],
  ] as const
  await page.route(`**/api/agent-availability/${linkId}`, async (route) => {
    const request = route.request()
    expect(request.method()).toBe('PUT')
    expect(request.headers()['x-workbench-creation-key']).toBe('x'.repeat(32))
    writes.push(request.postDataJSON())
    const failure = errors[writes.length - 1]
    if (failure)
      return route.fulfill({ status: failure[0], json: { error: failure[1] } })
    const targets = [guidedReview.id, linkId]
    return route.fulfill({
      json: {
        agent_availability: {
          ...settings,
          enabled_agent_ids: targets,
          linked_agents: [link],
        },
        auto_route: { id: 'auto', label: 'Auto-Route', enabled: true, targets },
      },
    })
  })
  await key.fill('x'.repeat(31))
  await add.click()
  await expect(key).toBeFocused()
  expect(writes).toEqual([])
  for (const [, code, problem] of errors) {
    if (code === 'not_a_specialist') await optIn.check()
    await key.fill('x'.repeat(32))
    await add.click()
    await expect(action.getByRole('alert')).toContainText(problem)
    await expect(key).toHaveValue('')
  }
  await expect(optIn).toBeChecked()
  await key.fill('x'.repeat(32))
  await add.click()
  await expect(
    page.getByText(/is available in Chat and included in Auto-Route/),
  ).toBeVisible()
  expect(writes).toEqual(
    [false, false, false, true, true].map((include_in_auto_route) => ({
      enabled: true,
      run_id: 'run-1',
      include_in_auto_route,
    })),
  )
  await page
    .getByRole('button', { name: `Open ${shownTarget} in Chat` })
    .click()
  const dialog = page.getByRole('dialog', { name: `Switch to ${shownTarget}?` })
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await openChat(page)
  await expect(page.locator('.user-message')).toContainText(
    'Keep this existing chat',
  )
  expect(state.requests).toHaveLength(1)
})

test('Add to Chat from an empty workspace respects a disabled link after another operator changes it', async ({
  page,
}) => {
  const config = {
    lab_evaluations: { enabled: true },
    agent_creation: creationCapability({ disabled: true, entra: 'creator' }),
    agent_availability: { ...availability, enabled_agent_ids: [] },
  }
  await openWorkspace(page, { config, startup: true })
  await mockEvaluate(page, {
    ...discovered,
    polls: [
      {
        ...passedCheck,
        chatCandidate: { ...chatCandidate, canAutoRoute: false },
      },
    ],
  })
  await landingActions(page)
    .getByRole('button', { name: 'Import an agent' })
    .click()
  await expect(
    page.getByRole('button', { name: 'Already in Foundry' }),
  ).toBeVisible()
  await followLink(page, '#benchmarks/run?run=run-1')
  const add = page.getByRole('button', { name: `Add ${shownTarget} to Chat` })
  await expect(add).toBeVisible()
  await expect(
    page.getByText(
      /Direct Chat only. Auto-Route needs a standalone specialist/,
    ),
  ).toBeVisible()
  await expect(
    page.getByRole('checkbox', { name: /Include in Auto-Route/ }),
  ).toHaveCount(0)
  await page.route(`**/api/agent-availability/${linkId}`, (route) =>
    route.fulfill({ status: 409, json: { error: 'availability_conflict' } }),
  )
  Object.assign(config.agent_availability, {
    linked_agents: [
      { ...link, can_auto_route: false, include_in_auto_route: false },
    ],
  })
  await add.click()
  await page.getByRole('button', { name: 'Manage in Browse agents' }).click()
  await expect(
    page.getByRole('button', { name: `Enable ${shownTarget} for Chat` }),
  ).toBeEnabled()
  await expect(
    page.getByRole('button', { name: `Chat with ${shownTarget}` }),
  ).toHaveCount(0)
})

for (const [title, poll, canManage] of [
  ['reader', passedCheck, false],
  ['failed check', quickCheckResult, true],
  ['legacy check', { ...passedCheck, chatCandidate: undefined }, true],
  ['benchmark', { ...passedCheck, benchmark: true }, true],
  ['stopped run', { ...passedCheck, state: 'stopped' }, true],
  [
    'recorded result',
    { ...passedCheck, report: { ...quickCheck.report, mode: 'recorded' } },
    true,
  ],
] as const) {
  test(`Add to Chat is not offered for a ${title}`, async ({ page }) => {
    await openWorkspace(page, {
      config: {
        lab_evaluations: { enabled: true },
        agent_availability: { ...availability, can_manage: canManage },
      },
    })
    await mockEvaluate(page, { ...discovered, polls: [poll] })
    await followLink(page, '#benchmarks/run?run=run-1')
    await expect(
      page.getByRole('heading', {
        name: `${poll.benchmark ? 'Benchmark' : 'Quick Check'} for ${shownTarget}`,
      }),
    ).toBeVisible()
    await expect(page.getByRole('group', { name: 'Add to Chat' })).toHaveCount(
      0,
    )
  })
}

for (const colorScheme of ['light', 'dark'] as const) {
  test(`Analyze heatmap opens and restores keyboard focus in ${colorScheme} at 1000px`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1000, height: 1000 })
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    await mockEvaluate(page, {
      ...discovered,
      saved: [
        {
          runId: 'run-1',
          agent: `foundry:${target}`,
          label: target,
          state: 'done',
          finishedAt,
        },
      ],
      polls: [quickCheckResult],
    })
    await page.goto('/#benchmarks')
    await page.getByRole('button', { name: 'Open result', exact: true }).click()
    const heatmap = page.getByRole('region', { name: 'Failure heatmap' })
    const first = heatmap.getByRole('button', {
      name: /Question 1.*Did not pass a check/,
    })
    const second = heatmap.getByRole('button', {
      name: /Question 2.*Passed/,
    })
    await expect(first).toHaveAttribute('tabindex', '0')
    await expect(second).toHaveAttribute('tabindex', '-1')
    await expect(heatmap.getByText('Answer contains · 1 scored')).toBeVisible()
    await heatmap.evaluate((element) =>
      element.scrollIntoView({ block: 'start' }),
    )
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
      .toBe(1000)
    await page.screenshot({
      path: testInfo.outputPath(`failure-heatmap-${colorScheme}.png`),
    })
    await first.focus()
    await page.keyboard.press('ArrowDown')
    await expect(second).toBeFocused()
    await page.keyboard.press('ArrowUp')
    await expect(first).toBeFocused()
    await page.keyboard.press('Enter')
    const drawer = page.getByRole('dialog', {
      name: 'Case details: Question 1',
    })
    await expect(drawer.getByRole('button', { name: 'Close' })).toBeFocused()
    await expect(drawer).toContainText('the expected point was not found')
    await expect(drawer).toContainText('800 / 300')
    await expect(drawer).toContainText('2.2 s')
    await expect(drawer).toContainText('$0.004')
    await expect(drawer).toContainText('Text not stored for privacy')
    await expect(drawer).not.toContainText('What is the refund policy?')
    await page.screenshot({
      path: testInfo.outputPath(`case-drawer-${colorScheme}.png`),
    })
    await page.keyboard.press('Escape')
    await expect(drawer).toBeHidden()
    await expect(first).toBeFocused()
    await heatmap
      .getByRole('combobox', { name: 'Outcome', exact: true })
      .selectOption('passed')
    await expect(first).toHaveCount(0)
    await expect(second).toHaveAttribute('tabindex', '0')
    await heatmap
      .getByRole('combobox', { name: 'Category', exact: true })
      .selectOption('Answer contains')
    await expect(heatmap.getByRole('status')).toHaveText(
      'No cases match these filters.',
    )
  })

  test(`desktop benchmark overview and guided steps in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    const evaluation = await mockEvaluate(page, {
      ...discovered,
      polls: [quickCheckResult],
    })
    await page.goto('/#benchmarks')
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

    const newBenchmark = page.getByRole('button', {
      name: 'New benchmark',
      exact: true,
    })
    await expect(newBenchmark).toBeVisible()
    await expect(
      page.getByRole('link', { name: 'New benchmark', exact: true }),
    ).toHaveCount(0)
    await newBenchmark.press('Enter')
    await expect(page).toHaveURL(/#benchmarks\/connect$/)
    await expect(
      page.getByRole('heading', { name: 'Connect an agent' }),
    ).toBeFocused()
    const flow = setupSteps(page)
    const connect = flow.getByRole('link', { name: 'Connect' })
    await expect(connect).toHaveAttribute('aria-current', 'step')
    await connect.focus()
    await page.keyboard.press('Tab')
    await expect(flow.getByRole('link', { name: 'Configure' })).toBeFocused()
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
      .getByLabel('Words the answer must contain for question 1 (optional)')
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
    const summary = page.getByRole('region', { name: 'What will run' })
    await expect(summary).toContainText('support-agent v2')
    await expect(summary).toContainText('Your own questions · 2 questions')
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
    await benchmarkPage(page, 'Results').click()
    await expect(
      page.getByRole('heading', { name: 'Results from your run', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByText(
        'Saved in this Lab. It is not one of the reference reports.',
      ),
    ).toBeVisible()
    const scorecard = page.getByRole('article', { name: shownTarget })
    await expect(scorecard.getByText('2 questions attempted')).toBeVisible()
    await expect(
      scorecard.getByText(version.model, { exact: true }).first(),
    ).toBeVisible()
    await expect(
      scorecard.getByText('Checks passed', { exact: true }),
    ).toBeVisible()
    await expect(
      scorecard.getByText('of 2 checked', { exact: true }),
    ).toBeVisible()
    await expect(scorecard.getByText('First words: Not measured')).toBeVisible()
    await expect(scorecard.getByText('support-triage-v2')).toHaveCount(0)
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-results-${colorScheme}.png`,
    )
    await page.getByRole('link', { name: 'Improve from these results' }).click()
    await expect(
      page.getByRole('heading', { name: 'Review cases that did not pass' }),
    ).toBeVisible()
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download optimizer JSONL' }).click()
    expect((await download).suggestedFilename()).toBe(
      'benchmark-optimizer-tasks.jsonl',
    )
    await benchmarkPage(page, 'Results').click()
    await page.getByRole('button', { name: 'Back to Benchmarks' }).click()
    await expect(page).toHaveURL(/#benchmarks$/)
    await benchmarkPage(page, 'Compare').click()
    await expect(
      page.getByRole('heading', { name: 'Compare runs of the same test set' }),
    ).toBeVisible()
    await followLink(page, '#benchmarks/improve')
    await expect(page.getByRole('link', { name: 'Open Results' })).toBeVisible()
    await page.goBack()
    await expect(benchmarkPage(page, 'Compare')).toHaveAttribute(
      'aria-current',
      'page',
    )
    await openSetupStep(page, 'Configure')
    await expect(questions).toHaveValue(
      'What is the refund policy?\nWhen should I escalate?',
    )
    await expect(
      page.getByLabel(
        'Words the answer must contain for question 1 (optional)',
      ),
    ).toHaveValue('Refunds require a receipt.')
    await page
      .getByLabel('Agent', { exact: true })
      .selectOption('created-my-agent')
    await page.getByRole('button', { name: 'Continue to Run' }).click()
    await expect(summary).toContainText('My own agent')
    await expect(
      page.getByRole('button', { name: 'Start evaluation' }),
    ).toBeVisible()
    await benchmarkPage(page, 'Compare').click()
    await page.reload()
    await expect(
      page.getByRole('heading', { name: 'Compare runs of the same test set' }),
    ).toBeVisible()
    expect(evaluation.starts).toHaveLength(1)
  })

  test(`desktop populated overview in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    const evaluation = await mockEvaluate(page, {
      ...discovered,
      saved: [
        {
          runId: 'run-1',
          agent: 'foundry:support-agent@2',
          label: 'Support agent',
          state: 'done',
          finishedAt,
          headline: 'Checks completed',
        },
      ],
      polls: [quickCheckResult],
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
      page.getByRole('heading', { name: 'Results from your run' }),
    ).toBeVisible()
    await page.getByRole('link', { name: 'Review configuration' }).click()
    await expect(page.getByLabel('Agent', { exact: true })).toHaveValue(
      'foundry:support-agent',
    )
    await expect(page.getByLabel('Foundry version')).toHaveValue('2')
    const questions = page.getByRole('textbox', {
      name: 'Your own test questions',
    })
    await expect(questions).toHaveValue('')
    await questions.fill('When should I escalate?')
    const next = page.getByRole('button', { name: 'Continue to Run' })
    await expect(next).toBeEnabled()
    await next.click()
    await expect(
      page.getByRole('region', { name: 'What will run' }),
    ).toContainText('support-agent v2')
    expect(evaluation.starts).toEqual([])
  })
}

for (const colorScheme of ['light', 'dark'] as const) {
  for (const width of [1280, 1920]) {
    test(`benchmark presenter in ${colorScheme} at ${width}px`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({ width, height: width === 1280 ? 800 : 1080 })
      await page.emulateMedia({ colorScheme })
      await openWorkspace(page, {
        config: {
          foundry_portal:
            'https://ai.azure.com/nextgen/r/qqqqqru7TMyN3e7u7u7u7g,rg-lab,,lab-account,redacted-project',
        },
      })
      const evaluation = await mockEvaluate(page, {
        ...discovered,
        saved: [
          {
            runId: 'run-1',
            agent: `foundry:${target}`,
            label: 'Synthetic support agent',
            state: 'done',
            finishedAt,
            headline: 'Checks completed',
          },
        ],
        polls: [quickCheckResult],
      })
      await page.goto('/#benchmarks')
      await page
        .getByRole('button', { name: 'Open result', exact: true })
        .click()
      await expect(
        page.getByRole('article', { name: shownTarget }),
      ).toBeVisible()
      const polls = evaluation.polled
      const toggle = page.getByRole('button', {
        name: 'Presenter view',
        exact: true,
      })
      await toggle.focus()
      await page.keyboard.press('Enter')
      await expect(
        page.getByRole('heading', { name: 'Overview', exact: true }),
      ).toBeFocused()
      await expect(
        page.getByText('Quick Check · Indicative', { exact: false }),
      ).toBeVisible()
      await expect(page.getByText(target, { exact: false })).toHaveCount(0)
      await expect(page.getByText(shownTarget, { exact: false })).toHaveCount(0)
      await expect(page.locator('[href*="redacted-project"]')).toHaveCount(0)
      await expect(benchmarkNav(page)).toHaveCount(0)
      await page.keyboard.press('ArrowRight')
      await expect(
        page.getByRole('heading', { name: 'Scorecard' }),
      ).toBeFocused()
      await expect(page.getByText('Estimate', { exact: true })).toBeVisible()
      await page.evaluate(() => (document.activeElement as HTMLElement)?.blur())
      await screenshot(
        page,
        testInfo,
        `benchmark-presenter-${colorScheme}-${width}.png`,
      )
      await page.getByRole('button', { name: 'Next slide' }).click()
      await expect(
        page.getByText('This report covers one setup', { exact: false }),
      ).toBeVisible()
      await page.keyboard.press('ArrowRight')
      await expect(
        page.getByRole('heading', { name: 'Pass rate by kind of check' }),
      ).toBeVisible()
      await page.keyboard.press('ArrowLeft')
      await expect(
        page.getByRole('heading', { name: 'Comparison' }),
      ).toBeFocused()
      expect(evaluation.polled).toBe(polls)
      await page.keyboard.press('Escape')
      await expect(toggle).toBeFocused()
      await expect(
        page.getByRole('article', { name: shownTarget }),
      ).toBeVisible()
      await toggle.click()
      for (let index = 0; index < 4; index++)
        await page.keyboard.press('ArrowRight')
      await page.getByRole('button', { name: 'Exit and open Improve' }).click()
      await expect(
        page.getByRole('heading', { name: 'Improve from evidence' }),
      ).toBeFocused()
      await expect(
        page.getByRole('heading', { name: 'Review cases that did not pass' }),
      ).toBeVisible()
      await expect(
        page.getByRole('button', { name: 'Download optimizer JSONL' }),
      ).toHaveCount(0)
      expect(evaluation.starts).toHaveLength(0)
    })
  }
}

for (const colorScheme of ['light', 'dark'] as const) {
  test(`Improve lists failing cases with their missing words and links each to Analyze in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    const suite = savedSuite()
    const suites = await mockSuites(page, { suites: [suite] })
    await mockEvaluate(page, {
      ...discovered,
      saved: [
        {
          runId: 'run-1',
          agent: `foundry:${target}`,
          label: target,
          state: 'done',
          finishedAt,
        },
      ],
      polls: [
        {
          ...quickCheckResult,
          suite: {
            suiteId: suite.id,
            version: suite.version,
            fingerprint: suite.fingerprint,
          },
        },
      ],
    })
    await page.goto('/#benchmarks')
    await page.getByRole('button', { name: 'Open result', exact: true }).click()
    await expect(
      page.getByRole('region', { name: 'Failure heatmap' }),
    ).toBeVisible()
    await page.getByRole('link', { name: 'Improve from these results' }).click()
    await expect(
      page.getByRole('heading', { name: 'Improve from evidence' }),
    ).toBeFocused()
    await expect(
      page.getByText('Answer contains: 1 case not passed.', { exact: false }),
    ).toBeVisible()
    const list = page.getByRole('list', { name: 'Cases that did not pass' })
    const item = list.getByRole('listitem')
    await expect(item).toHaveCount(1)
    await expect(item).toContainText(
      'Failed: Answer contains the words to find',
    )
    await expect(item).toContainText('Words not found: “receipt”.')
    expect(suites.details).toEqual([`/${suite.id}?version=${suite.version}`])
    await page.evaluate(() => (document.activeElement as HTMLElement)?.blur())
    await screenshot(
      page,
      testInfo,
      `benchmark-improve-cases-${colorScheme}.png`,
    )
    await item.getByRole('link', { name: /Question 1 · repeat 1/ }).click()
    await expect(page).toHaveURL(
      /#benchmarks\/results\?case=your-question-1&repeat=1$/,
    )
    const drawer = page.getByRole('dialog', {
      name: 'Case details: Question 1',
    })
    await expect(drawer).toBeVisible()
  })
}

for (const entry of ['Chat', 'Browse', 'Connect'] as const) {
  test(`changing targets from ${entry} does not reopen a different run`, async ({
    page,
  }) => {
    await openWorkspace(page)
    await mockEvaluate(page, {
      ...discovered,
      saved: [
        {
          runId: 'run-1',
          agent: `foundry:${target}`,
          label: target,
          state: 'done',
          finishedAt,
        },
      ],
      polls: [quickCheckResult],
    })
    await page.goto('/#benchmarks')
    await page.getByRole('button', { name: 'Open result', exact: true }).click()
    const oldRun = page.getByRole('heading', {
      name: `Quick Check for ${shownTarget}`,
    })
    await expect(oldRun).toBeVisible()
    if (entry === 'Connect') {
      await openSetupStep(page, 'Connect')
      await page
        .getByRole('combobox', { name: 'Pinned version' })
        .selectOption('3')
      await openSetupStep(page, 'Run')
      await expect(
        page.getByRole('region', { name: 'What will run' }),
      ).toContainText('support-agent v3')
    } else {
      await openSection(page, entry === 'Chat' ? 'Chat' : 'Agents')
      await workspaceNav(page)
        .getByRole('button', {
          name: entry === 'Chat' ? 'Conversation' : entry,
          exact: true,
        })
        .click()
      if (entry === 'Browse') await revealAgentActions(page, guidedReview.label)
      else await page.locator('.agent-about > summary').click()
      await page
        .getByRole('button', {
          name: `Evaluate ${guidedReview.label}`,
          exact: true,
        })
        .click()
      await expect(
        page.getByRole('region', { name: 'What will run' }),
      ).toContainText(guidedReview.label)
    }
    await expect(page).toHaveURL(/#benchmarks\/run$/)
    await expect(oldRun).toHaveCount(0)
    await benchmarkPage(page, 'Results').click()
    await expect(page).toHaveURL(/#benchmarks\/results$/)
    await expect(oldRun).toHaveCount(0)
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
    setupSteps(page).getByRole('link', { name: 'Configure' }),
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
  await expect(page.getByRole('alert')).toContainText(
    'The Lab identity cannot read this project.',
  )
  await expect(
    page.getByRole('button', { name: 'Continue to Configure' }),
  ).toBeDisabled()
  denied = false
  await page.getByRole('button', { name: 'Reload Foundry agents' }).click()
  await expect(
    page.getByText('No agents in the connected Foundry project yet.', {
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

const checklist = (page: Page) =>
  page.getByRole('region', { name: 'Get started' })
const step = (page: Page, name: string) =>
  checklist(page)
    .getByRole('listitem')
    .filter({ has: page.getByRole('heading', { name }) })

for (const colorScheme of ['light', 'dark'] as const) {
  test(`a fresh user goes from Benchmarks to a first Quick Check and next steps in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    const saved: unknown[] = []
    const evaluation = await mockEvaluate(page, {
      ...discovered,
      status: { ...openStatus, foundryProject: 'contoso-agents' },
      saved,
      polls: [quickCheckResult],
    })
    await page.goto('/#benchmarks')
    const choices = page.getByRole('region', { name: 'Start a test' })
    await expect(choices).toContainText('Compare agents or versions')
    await expect(choices).toContainText('This result won’t appear in Compare.')
    await expect(checklist(page)).toContainText('2 of 4 done')
    await expect(step(page, 'The Lab can run checks')).toContainText('Done')
    await expect(step(page, 'Find your Foundry agents')).toContainText(
      '1 agent found in contoso-agents.',
    )
    const choose = step(page, 'Pick an agent and version')
    await expect(choose).toHaveAttribute('aria-current', 'step')
    await expect(step(page, 'Run a first Quick Check')).toContainText(
      'Not started',
    )
    await expect(
      page.getByRole('heading', { name: 'No runs in this Lab yet' }),
    ).toBeVisible()
    await screenshot(page, testInfo, `first-run-landing-${colorScheme}.png`)

    await choose.getByRole('button', { name: 'Choose an agent' }).click()
    await page
      .getByRole('combobox', { name: 'Foundry agent', exact: true })
      .selectOption('support-agent')
    // The latest runnable version is the default pin for a first run.
    await expect(
      page.getByRole('combobox', { name: 'Pinned version', exact: true }),
    ).toHaveValue('3')
    await page.getByRole('button', { name: 'Continue to Configure' }).click()
    await expect(
      page.getByRole('heading', { name: 'Configure your check' }),
    ).toBeFocused()
    await page.getByRole('button', { name: 'Use starter questions' }).click()
    const questions = page.getByRole('textbox', {
      name: 'Your own test questions',
      exact: true,
    })
    await expect(questions).toHaveValue(/What can you help me with\?/)
    await expect(
      page.getByRole('button', { name: 'Use starter questions' }),
    ).toHaveCount(0)
    await screenshot(page, testInfo, `first-run-configure-${colorScheme}.png`)
    await page.getByRole('button', { name: 'Continue to Run' }).click()
    expect(evaluation.starts).toEqual([])
    await page.getByRole('button', { name: 'Start Quick Check' }).click()
    await expect.poll(() => evaluation.starts.length).toBe(1)
    expect(evaluation.starts[0]).toMatchObject({
      agent: 'foundry:support-agent@3',
      testSetId: 'custom',
      customQuestions: [
        'What can you help me with?',
        'What kinds of requests should I not bring to you?',
        'Give me a short example of a task you handle well.',
      ],
    })

    saved.push({
      runId: 'run-1',
      agent: `foundry:${target}`,
      label: target,
      state: 'done',
      finishedAt,
    })
    await openBenchmarks(page)
    const next = page.getByRole('region', { name: 'What to do next' })
    await expect(next).toBeVisible()
    await expect(next).toContainText(
      'Compare needs Benchmarks from the same test set.',
    )
    await expect(checklist(page)).toHaveCount(0)
    await screenshot(page, testInfo, `first-run-next-${colorScheme}.png`)
    await next.getByRole('button', { name: 'Open latest result' }).click()
    await expect(
      page.getByRole('heading', { name: 'Results from your run', exact: true }),
    ).toBeVisible()
  })
}

test('a blocked first run says what is wrong and who can fix it', async ({
  page,
}, testInfo) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    status: {
      ...openStatus,
      enabled: false,
      reason:
        'Running evaluations is not turned on yet. A Lab admin enables running.',
    },
  })
  let agents: { status: number; json: unknown } = {
    status: 403,
    json: {
      error: {
        code: 'foundry_permission_missing',
        message:
          "The Lab's managed identity doesn't have permission to read agents in the connected project. Ask your Lab admin or the project owner to give it the Foundry User role on that project.",
      },
    },
  }
  await page.route('**/api/evaluate/agents?source=foundry', (route) =>
    route.fulfill(agents),
  )
  await page.goto('/#benchmarks')
  const running = step(page, 'The Lab can run checks')
  await expect(running).toContainText('Needs attention')
  await expect(running).toContainText('A Lab admin enables running.')
  const discovery = step(page, 'Find your Foundry agents')
  await expect(discovery).toContainText('Foundry User role')
  await expect(checklist(page)).toContainText('0 of 4 done')
  await screenshot(page, testInfo, 'first-run-blocked.png')

  agents = { status: 200, json: [] }
  await discovery.getByRole('button', { name: 'Reload Foundry agents' }).click()
  await expect(discovery).toContainText(
    'No agents in the connected Foundry project yet.',
  )
  await expect(discovery).toContainText('Foundry User role')
  // Nothing is claimed for a step the Lab hasn't confirmed.
  await expect(running).not.toContainText('Done')
  await discovery
    .getByRole('button', { name: 'Test a Lab agent instead' })
    .click()
  await expect(
    page.getByRole('heading', { name: 'Configure your check' }),
  ).toBeVisible()
})

test('Connect pins a runnable hosted version and explains one it cannot run', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    foundryAgents: [
      { name: 'hosted-agent', kind: 'hosted', latestVersion: '2' },
    ],
    foundryVersions: [
      {
        version: '2',
        kind: 'hosted',
        model: null,
        runnable: false,
        blocker: {
          reason: 'The hosted endpoint no longer serves only this version.',
          next: 'Choose the version it serves.',
        },
      },
      { version: '1', kind: 'hosted', model: null, runnable: true },
    ],
  })
  await page.goto('/#benchmarks/connect')
  await page
    .getByRole('combobox', { name: 'Foundry agent', exact: true })
    .selectOption('hosted-agent')
  const pin = page.getByRole('combobox', {
    name: 'Pinned version',
    exact: true,
  })
  await expect(pin).toHaveValue('1')
  const go = page.getByRole('button', { name: 'Continue to Configure' })
  await expect(go).toBeEnabled()
  await pin.selectOption('2')
  await expect(
    page.getByText(
      'The hosted endpoint no longer serves only this version. Choose the version it serves.',
    ),
  ).toBeVisible()
  await expect(go).toBeDisabled()
  // The blocked choice stays on Connect; it never becomes the shared pin.
  await openBenchmarks(page)
  const choose = step(page, 'Pick an agent and version')
  await expect(choose).toContainText('Next')
  await expect(choose).not.toContainText('Done')
  await expect(choose).not.toContainText('version 2')
  await expect(
    choose.getByRole('button', { name: 'Choose an agent' }),
  ).toBeVisible()
  await openSetupStep(page, 'Configure')
  await expect(page.getByLabel('Foundry version')).toHaveValue('1')
})

test('starter questions never reuse earlier words the answer must contain', async ({
  page,
}) => {
  await openWorkspace(page)
  const evaluation = await mockEvaluate(page, discovered)
  await page.goto('/#benchmarks/connect')
  await page
    .getByRole('combobox', { name: 'Foundry agent', exact: true })
    .selectOption('support-agent')
  await page.getByRole('button', { name: 'Continue to Configure' }).click()
  const questions = page.getByRole('textbox', {
    name: 'Your own test questions',
    exact: true,
  })
  await questions.fill('What can you help me with?')
  await page
    .getByLabel('Words the answer must contain for question 1 (optional)')
    .fill('refunds')
  await questions.fill('')
  await page.getByRole('button', { name: 'Use starter questions' }).click()
  await expect(
    page.getByLabel('Words the answer must contain for question 1 (optional)'),
  ).toHaveValue('')
  await page.getByRole('button', { name: 'Continue to Run' }).click()
  await page.getByRole('button', { name: 'Start Quick Check' }).click()
  await expect.poll(() => evaluation.starts.length).toBe(1)
  expect(evaluation.starts[0]).toMatchObject({
    customQuestions: [
      'What can you help me with?',
      'What kinds of requests should I not bring to you?',
      'Give me a short example of a task you handle well.',
    ],
  })
})

test('a finished Lab agent run unlocks next steps without Foundry, and configures that agent again', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    saved: [
      {
        runId: 'run-1',
        agent: 'created-my-agent',
        label: 'My own agent',
        state: 'done',
        finishedAt,
      },
    ],
    polls: [run({ agent: 'created-my-agent', state: 'done' })],
  })
  await page.route('**/api/evaluate/agents?source=foundry', (route) =>
    route.fulfill({
      status: 403,
      json: {
        error: {
          code: 'foundry_permission_missing',
          message: 'Give the Lab identity the Foundry User role.',
        },
      },
    }),
  )
  await page.goto('/#benchmarks')
  const next = page.getByRole('region', { name: 'What to do next' })
  await expect(next).toBeVisible()
  await expect(checklist(page)).toHaveCount(0)
  await next.getByRole('button', { name: 'Benchmark this agent' }).click()
  await expect(
    page.getByRole('heading', { name: 'Configure your check' }),
  ).toBeVisible()
  await expect(page.getByLabel('Agent', { exact: true })).toHaveValue(
    'created-my-agent',
  )
})

test('a finished run can open Compare with a compatible baseline from Overview', async ({
  page,
}) => {
  const workspace = await openWorkspace(page)
  await mockEvaluate(page, {
    saved: [
      {
        runId: 'lab-run-support-v2',
        agent: `foundry:${target}`,
        state: 'done',
        finishedAt,
      },
    ],
    polls: [
      run({
        runId: 'lab-run-support-v2',
        agent: `foundry:${target}`,
        state: 'done',
        report: comparisons.matched.report,
      }),
    ],
  })
  const compare = await mockComparisons(page, {
    failRunsOnce: true,
    runs: {
      runs: comparisons.runs.runs
        .filter((item) =>
          [
            'lab-run-support-v1',
            'lab-run-support-v2',
            'lab-run-sales',
          ].includes(item.id),
        )
        .map((item) =>
          item.id === 'lab-run-support-v1'
            ? { ...item, pass_rate: 0.829 }
            : item,
        ),
    },
  })
  await page.goto('/#benchmarks')
  const next = page.getByRole('region', { name: 'What to do next' })
  await expect(next.getByRole('status')).toContainText(
    'The saved runs did not load.',
  )
  await next.getByRole('button', { name: 'Retry matching runs' }).click()
  await expect(next).toContainText('Use Support agent v1 as the baseline.')
  const latest = page.getByRole('region', { name: /^Latest result/ })
  await expect(latest).toContainText('Up 0.4 percentage points')
  await expect(latest).toContainText('Each run used 6 cases × 3 repeats.')
  await expect(latest).toContainText('Observed change, not a verdict.')
  await next.getByRole('link', { name: 'Compare latest result' }).click()
  await expect(
    page.getByRole('region', { name: 'Within limits' }),
  ).toBeVisible()
  expect(compare.requests.at(-1)?.searchParams.get('ids')).toBe(
    'lab-run-support-v1,lab-run-support-v2',
  )
  expect(compare.requests.at(-1)?.searchParams.get('baseline')).toBe(
    'lab-run-support-v1',
  )
  expect(workspace.requests).toHaveLength(0)
})

test('the checklist reads saved runs again when a run it follows ends', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    ...discovered,
    polls: [run({ agent: `foundry:${target}`, state: 'done', finishedAt })],
  })
  let reads = 0
  await page.route('**/api/evaluate/runs', (route) => {
    reads++
    return route.fulfill({
      json: [
        {
          runId: 'run-1',
          agent: `foundry:${target}`,
          label: target,
          ...(reads === 1
            ? { state: 'running', finishedAt: null }
            : { state: 'done', finishedAt }),
        },
      ],
    })
  })
  await page.goto('/#benchmarks')
  await expect(
    page.getByRole('region', { name: 'What to do next' }),
  ).toBeVisible()
  expect(reads).toBeGreaterThan(1)
})

test('shows metrics as loading until the run arrives', async ({ page }) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    ...discovered,
    saved: [
      {
        runId: 'run-1',
        agent: 'foundry:support-agent@2',
        label: 'Support agent',
        state: 'done',
        finishedAt,
        headline: 'Checks completed',
      },
    ],
    polls: [quickCheckResult],
  })
  let release = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/evaluate/runs/run-1', async (route) => {
    await held
    await route.fallback()
  })
  await page.goto('/#benchmarks')
  const table = page.getByRole('table', { name: 'Recent Lab runs' })
  await expect(table.getByRole('cell', { name: /^Loading…/ })).toHaveCount(3)
  await expect(table.getByText('Not measured')).toHaveCount(0)
  release()
  await expect(table.getByText('50%')).toBeVisible()
  await expect(table.getByRole('cell', { name: /^Loading…/ })).toHaveCount(0)
})

test('shows metrics as pending while a run is still going', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page, {
    ...discovered,
    saved: [
      {
        runId: 'run-1',
        agent: 'foundry:support-agent@2',
        label: 'Support agent',
        state: 'running',
        finishedAt: null,
        headline: '',
      },
    ],
    polls: [{ ...quickCheckResult, state: 'running', report: null }],
  })
  await page.goto('/#benchmarks')
  const table = page.getByRole('table', { name: 'Recent Lab runs' })
  await expect(table.getByRole('cell', { name: /^Pending/ })).toHaveCount(3)
  await expect(table.getByText('Not measured')).toHaveCount(0)
})

test('empty Analyze and Improve offer a way to start', async ({ page }) => {
  await openWorkspace(page)
  await mockEvaluate(page, discovered)
  await page.route('**/api/experiments', (route) =>
    route.fulfill({ json: { reports: [] } }),
  )
  for (const step of ['results', 'improve']) {
    await page.goto(`/#benchmarks/${step}`)
    await expect(
      page.getByRole('link', { name: 'Set up a Benchmark' }),
    ).toHaveAttribute('href', '#benchmarks/configure')
  }
})
