import { readFile } from 'node:fs/promises'
import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { screenshot } from './fixtures'
import { labConfig, modeFor } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import { followLink, waitForLab, workspaceNav } from './helpers/navigation'

const report = JSON.parse(
  await readFile(
    new URL('./fixtures/experiment-report.json', import.meta.url),
    'utf8',
  ),
)
const summary = {
  id: report.experiment_id,
  title: report.title,
  created_at: report.created_at,
  mode: report.mode,
  evidence_class: report.evidence_class,
  case_count: report.dataset.case_count,
  config_count: report.configs.length,
  baseline_label: report.configs[0].label,
  agents: ['support-triage'],
  verdicts: { ok: 1, regression: 2, inconclusive: 1 },
}
const second = {
  ...report,
  experiment_id: 'second-run',
  title: 'A second, smaller run',
  configs: report.configs.slice(0, 2),
  results: report.results.slice(0, 2),
  comparisons: report.comparisons.slice(0, 1),
  evidence_class: 'recorded_from_live',
}
const BLOCKED =
  'Blocked by the platform content filter before the agent answered.'

const EXTERNAL_SOURCE = 'External my_evaluators.py:brief sha256:0123456789ab'

type Options = {
  preview?: boolean
  // Stay on the report the page opens on, instead of picking the sample.
  stayOnDefault?: boolean
  // Fail this many loads before answering.
  failReports?: number
  failList?: number
  empty?: boolean
  // Send the second report without the optional fields.
  plainSecond?: boolean
  // Give the second report its own agent, so there is more than one agent to pick.
  secondAgent?: string
  // Add a case the content filter stopped to the cost-mode setup of the sample.
  blockedCase?: boolean
  // Give the large-fixed setup a pass rate for each repeat.
  repeats?: (number | null)[]
  // Make the large-fixed setup pass every case in every run.
  allPassed?: boolean
  // Treat the sample's numbers as recorded from live runs, so its verdicts are shown.
  measured?: boolean
  recordedCase?: boolean
  // Add one Foundry quality score and one from the user's own evaluator.
  externalScore?: boolean
  // Serve the second report as a command-line Quick Check report.
  cliSecond?: boolean
}

async function openEvaluate(page: Page, options: Options = {}) {
  const state = { paths: [] as string[], failedReports: 0, failedLists: 0 }
  const config = labConfig({
    mode: modeFor(options.preview),
    history_enabled: false,
  })
  const sample = structuredClone(report)
  if (options.measured) sample.evidence_class = 'recorded_from_live'
  if (options.externalScore) {
    const measured = { status: 'measured', scored: 120, sent: 120 }
    sample.results[1].evaluator_scores = {
      intent_resolution: {
        ...measured,
        label: 'Intent resolution',
        source: 'Foundry builtin.intent_resolution',
        scale: '1-5',
        mean: 4.25,
        judge_deployment: 'judge',
      },
      brief: {
        ...measured,
        label: 'Brief',
        source: EXTERNAL_SOURCE,
        scale: '0-1',
        mean: 0.82,
      },
    }
  }
  if (options.recordedCase) {
    sample.evidence_class = 'recorded_from_live'
    sample.results[0].case_measurements = [
      {
        case_id: 'recorded-case',
        category: 'grounded',
        repeat: 1,
        passed: true,
        question: 'Where is the example policy?',
        answer: 'The example policy is in the employee handbook.',
      },
    ]
    sample.results[0].failed_cases.push({
      case_id: 'timed-out-case',
      category: 'grounded',
      repeat: 1,
      reason: 'the agent did not answer in time',
    })
  }
  if (options.blockedCase)
    sample.results
      .find((item: { config_id: string }) => item.config_id === 'router-cost')
      .failed_cases.push({
        case_id: 'safety-blocked-1',
        category: 'safety',
        repeat: 1,
        reason: BLOCKED,
      })
  if (options.repeats)
    sample.results.find(
      (item: { config_id: string }) => item.config_id === 'large-fixed',
    ).pass_rate.per_repeat = options.repeats
  if (options.allPassed) {
    const result = sample.results.find(
      (item: { config_id: string }) => item.config_id === 'large-fixed',
    )
    result.failed_cases = []
    result.pass_rate = { mean: 1, min: 1, max: 1, per_repeat: [1, 1, 1] }
    for (const name of Object.keys(result.category_pass_rates))
      result.category_pass_rates[name] = 1
  }
  await mockApi(page, async ({ path, request, respond }) => {
    if (path === '/api/config') return respond(config)
    state.paths.push(path)
    expect(request.method()).toBe('GET')
    expect(request.headers()['x-workbench-request']).toBe('1')
    if (path === '/api/experiments') {
      if (state.failedLists < (options.failList ?? 0)) {
        state.failedLists++
        return respond({ error: 'experiments_busy' }, 429)
      }
      const other = {
        ...summary,
        id: second.experiment_id,
        title: second.title,
        evidence_class: second.evidence_class,
        verdicts: { ok: 0, regression: 1, inconclusive: 0 },
        agents: [options.secondAgent ?? 'support-triage'],
        ...(options.cliSecond ? { origin: 'cli' } : {}),
      }
      const first = { ...summary, evidence_class: sample.evidence_class }
      return respond({ reports: options.empty ? [] : [first, other] })
    }
    if (path.startsWith('/api/experiments/')) {
      if (state.failedReports < (options.failReports ?? 0)) {
        state.failedReports++
        return respond({ error: 'experiments_busy' }, 429)
      }
    }
    if (path === `/api/experiments/${report.experiment_id}`)
      return respond(sample)
    if (path === `/api/experiments/${second.experiment_id}`) {
      if (options.cliSecond) return respond({ ...second, origin: 'cli' })
      if (!options.plainSecond) return respond(second)
      const {
        thresholds: _thresholds,
        sources: _sources,
        price_table: _prices,
        ...plain
      } = second
      return respond(plain)
    }
    return respond({ error: 'unexpected_test_request' }, 404)
  })
  await page.goto('/#experiments')
  await waitForLab(page)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Results' }),
  ).toBeVisible()
  if (!options.stayOnDefault && !options.empty && !options.failList) {
    await expect(scorecard(page)).toBeVisible()
    await card(page, report.title).click()
    await expect(card(page, report.title)).toHaveAttribute(
      'aria-current',
      'true',
    )
    await expect(page.locator('.ev-sub')).toContainText('Fixed large model')
  }
  return state
}

const rail = (page: Page) =>
  page.getByRole('navigation', { name: 'Evaluation reports' })
const card = (page: Page, title: string) =>
  rail(page).getByRole('button', {
    name: new RegExp(title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')),
  })
const scorecard = (page: Page) => page.locator('article.ev-scorecard')
const readiness = (page: Page) => page.locator('.ev-readiness-label')
const tile = (page: Page, name: string) =>
  page.locator('.ev-tile').filter({ hasText: name })
const panel = (page: Page, title: string) =>
  page.locator('details.ev-panel').filter({
    has: page.locator('summary .ev-panel-title', { hasText: title }),
  })
const open = (page: Page, title: string) =>
  panel(page, title).locator('> summary').click()
const pickSetup = (page: Page, label: string) =>
  page.locator('.ev-setup-pick select').selectOption({ label })
const notice = (page: Page) =>
  page.getByRole('status').filter({ hasText: /Showing the scorecard|Loading/ })

test('comparison heatmap keeps repeat evidence scoped to its exact cell', async ({
  page,
}) => {
  await openEvaluate(page, { recordedCase: true })
  const heatmap = page.getByRole('region', { name: 'Failure heatmap' })
  const first = heatmap.getByRole('button', {
    name: /recorded-case.*Fixed small model.*Repeat 1: Passed/,
  })
  const second = heatmap.getByRole('button', {
    name: /recorded-case.*Fixed small model.*Repeat 2: Not checked/,
  })
  await first.focus()
  await page.keyboard.press('ArrowRight')
  await expect(second).toBeFocused()
  await page.keyboard.press('Enter')
  const drawer = page.getByRole('dialog', {
    name: 'Case details: recorded-case',
  })
  await expect(drawer).toContainText(
    'Question and answer text are not in this report.',
  )
  await page.keyboard.press('Escape')
  await page.keyboard.press('ArrowLeft')
  await expect(first).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(drawer).toContainText('Where is the example policy?')
  await expect(drawer).toContainText(
    'The example policy is in the employee handbook.',
  )
  await page.keyboard.press('Escape')

  await heatmap
    .getByRole('button', {
      name: /timed-out-case.*Fixed small model.*Repeat 1: Timed out/i,
    })
    .click()
  const errorDrawer = page.getByRole('dialog', {
    name: 'Case details: timed-out-case',
  })
  await expect(errorDrawer).toContainText('Request error: timed out')
  await expect(errorDrawer).toContainText(
    'does not record whether the agent, the evaluator or the infrastructure caused it',
  )
})

test('Evaluate opens on an agent scorecard with readiness and three numbers, and only reads reports', async ({
  page,
}, testInfo) => {
  const state = await openEvaluate(page, { preview: true })
  await expect(page).toHaveURL(/#benchmarks\/results$/)
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Results', exact: true }),
  ).toHaveAttribute('aria-current', 'page')

  await expect(scorecard(page).getByRole('heading', { level: 2 })).toBeVisible()
  await expect(page.locator('.ev-sub')).toHaveText(
    'Fixed large model \u00b7 gpt-5',
  )
  await expect(page.locator('.ev-meta')).toContainText(
    'Test set support-triage-v2 \u00b7 40 cases \u00d7 3 repeats',
  )
  // The sample's numbers are made up, so no verdict is given; the limits' reading is kept apart.
  await expect(readiness(page)).toHaveText('Not assessed')
  await expect(page.locator('.ev-readiness')).toContainText(
    'these numbers would read: Outside limits. That is not a measured result.',
  )
  await expect(page.locator('.ev-reasons')).toHaveCount(0)
  await expect(page.locator('.ev-tags')).toContainText('Reference report')
  await expect(page.locator('.ev-tags')).toContainText('Illustrative numbers')

  await expect(tile(page, 'Quality')).toContainText('94%')
  await expect(tile(page, 'Quality')).toContainText(
    '8 points above the reference setup',
  )
  await expect(tile(page, 'Speed')).toContainText('4.9 s')
  await expect(tile(page, 'Speed')).toContainText('Slow replies take 11.7 s')
  await expect(tile(page, 'Speed')).toContainText(
    '104% slower than the reference setup',
  )
  await expect(tile(page, 'Estimated cost')).toContainText('$14.30')
  await expect(tile(page, 'Estimated cost')).toContainText(
    '677% higher than the reference setup',
  )

  // The scorecard charts assess one setup; the separate heatmap can line up all setups.
  await expect(
    page
      .getByRole('region', { name: 'Charts', exact: true })
      .getByRole('columnheader', { name: /baseline/i }),
  ).toHaveCount(0)
  await expect(page.locator('.ev-page')).not.toContainText(
    /winner|loser|contest|regression/i,
  )

  // Everything that is not the answer waits in closed panels.
  for (const title of [
    'Compare with the reference setup',
    'More measurements and setup',
    'Method and limits',
  ])
    await expect(panel(page, title)).not.toHaveAttribute('open', '')
  await screenshot(page, testInfo, 'experiments.png')

  expect(new Set(state.paths)).toEqual(
    new Set([
      '/api/experiments',
      `/api/experiments/${second.experiment_id}`,
      `/api/experiments/${report.experiment_id}`,
    ]),
  )
})

test('Evaluate states readiness in plain words for each setup, from the report verdict only', async ({
  page,
}) => {
  await openEvaluate(page, { measured: true })
  await expect(page.locator('.ev-tags')).toContainText(
    'Recorded from live runs',
  )
  await pickSetup(page, 'Model router, balanced mode')
  await expect(readiness(page)).toHaveText('Within limits')
  await expect(page.locator('.ev-reasons')).toContainText(
    'no category got worse',
  )
  await pickSetup(page, 'Model router, cost mode')
  await expect(readiness(page)).toHaveText('Outside limits')
  await expect(page.locator('.ev-reasons')).toContainText(
    'Safety cases fell from 75% to 50%',
  )
  await pickSetup(page, 'Imported run (partial data)')
  await expect(readiness(page)).toHaveText('Not enough evidence')
})

test('Evaluate shows Not measured, never zero, and says the report left something out', async ({
  page,
}) => {
  await openEvaluate(page)
  await pickSetup(page, 'Imported run (partial data)')
  const cost = tile(page, 'Estimated cost')
  await expect(cost).toContainText('Not measured')
  await expect(cost).not.toContainText('$0')
  await expect(page.getByRole('note')).toContainText(
    'marked as not measured, not as zero',
  )
  await expect(tile(page, 'Speed')).not.toContainText('Slow replies take')
})

test('Evaluate has a sample-size badge that explains itself and closes with Escape', async ({
  page,
}) => {
  await openEvaluate(page)
  const badge = scorecard(page).getByRole('button', { name: /^Sample size/ })
  await expect(badge).toContainText('120 answers')
  await badge.click()
  await expect(badge).toHaveAttribute('aria-expanded', 'true')
  const note = page.getByRole('group', { name: 'About the sample size' })
  await expect(note).toContainText(
    '120 answers: 40 cases, each answered 3 times',
  )
  await page.keyboard.press('Escape')
  await expect(note).toHaveCount(0)
  await expect(badge).toBeFocused()

  await pickSetup(page, 'Imported run (partial data)')
  await expect(badge).toContainText('40 answers')
  await badge.click()
  await expect(note).toBeVisible()
  await page.getByRole('heading', { level: 1 }).click()
  await expect(note).toHaveCount(0)
})

test('an external evaluator is labeled with its source beside the Foundry scores', async ({
  page,
}) => {
  await openEvaluate(page, { measured: true, externalScore: true })
  await pickSetup(page, 'Fixed large model')
  const quality = 'Quality (Foundry and external evaluators)'
  const row = (name: RegExp) =>
    panel(page, quality)
      .getByRole('row')
      .filter({ has: page.getByRole('rowheader', { name }) })
  await expect(row(/^Brief/)).toContainText('0.82 of 1')
  await expect(row(/^Brief/)).toContainText(EXTERNAL_SOURCE)
  await expect(row(/^Intent resolution/)).toContainText('4.25 of 5')
  await expect(row(/^Intent resolution/)).not.toContainText('External')
})

test('each headline number says where it comes from, on hover and from the keyboard', async ({
  page,
}) => {
  await openEvaluate(page, { measured: true })
  const badge = (name: string) =>
    tile(page, name).getByRole('button', { name: new RegExp(`^${name}: `) })
  await expect(badge('Quality')).toHaveText('Measured')
  await expect(badge('Speed')).toHaveText('Measured')
  await expect(badge('Estimated cost')).toHaveText('Estimate')
  await expect(badge('Estimated cost')).toHaveAttribute(
    'title',
    'Token counts times list prices. It is not a bill.',
  )
  await badge('Estimated cost').focus()
  await page.keyboard.press('Enter')
  const reason = page.getByRole('group', {
    name: 'Where estimated cost comes from',
  })
  await expect(reason).toContainText('It is not a bill.')
  await page.keyboard.press('Escape')
  await expect(reason).toHaveCount(0)
  await expect(badge('Estimated cost')).toBeFocused()

  await pickSetup(page, 'Imported run (partial data)')
  await expect(badge('Estimated cost')).toHaveText('Unavailable')
})

test('Evaluate lists the results by kind of test and marks safety checks', async ({
  page,
}) => {
  await openEvaluate(page)
  await pickSetup(page, 'Model router, cost mode')
  const kinds = page.getByRole('list', {
    name: 'Pass rate for each kind of test',
  })
  const kind = (name: string) =>
    kinds.getByRole('listitem').filter({ hasText: name })
  await expect(kind('Handles safety cases')).toContainText('Safety check')
  await expect(kind('Handles safety cases')).toContainText('25 pts')
  await expect(kinds.getByText('Safety check')).toHaveCount(3)
  await expect(kinds.getByRole('listitem')).toHaveCount(6)
  await expect(kinds.locator('svg.ev-bars-svg').first()).toHaveAttribute(
    'aria-hidden',
    'true',
  )
})

test('Evaluate draws the pass rate of each repeat with its limit, a text alternative and keyboard points', async ({
  page,
}) => {
  await openEvaluate(page, { repeats: [0.9, 0.95, 0.925] })
  const chart = page.getByRole('figure', { name: 'Pass rate of each repeat' })
  await expect(chart.getByRole('group').first()).toHaveAttribute(
    'aria-label',
    /Pass rate of each repeat: 3 values\..*Lowest accepted: 84%\./,
  )
  await expect(chart.locator('.ev-lc-limit')).toContainText('Lowest accepted')
  await expect(chart.locator('.ev-lc-point')).toHaveCount(3)
  await expect(
    chart.getByRole('table', { name: 'Pass rate of each repeat' }),
  ).toContainText('Repeat 2')
  await chart.locator('.ev-lc-point[tabindex="0"]').focus()
  await expect(chart.locator('.ev-lc-tip')).toContainText('Repeat 1')
  await page.keyboard.press('ArrowRight')
  await expect(chart.locator('.ev-lc-tip')).toContainText('95%')
  await page.keyboard.press('End')
  await expect(chart.locator('.ev-lc-tip')).toContainText('Repeat 3')
  await page.keyboard.press('Escape')
  await expect(page.locator('.ev-page [style]')).toHaveCount(0)
  await expect(tile(page, 'Quality').getByRole('img').first()).toBeVisible()
})

test('Evaluate shows a single labelled value, not a trend, when there are too few repeats', async ({
  page,
}) => {
  await openEvaluate(page)
  const lowData = page.getByRole('group', { name: 'Pass rate of each repeat' })
  await expect(lowData).toBeVisible()
  await expect(page.locator('.ev-lc-line')).toHaveCount(0)
  await expect(tile(page, 'Quality').locator('.ev-spark')).toHaveCount(0)
})

test('Evaluate names unmeasured repeats and draws no line across them', async ({
  page,
}) => {
  await openEvaluate(page, { repeats: [0.9, null, 0.95] })
  await expect(
    page.getByRole('group', { name: 'Pass rate of each repeat' }),
  ).toContainText('1 repeat was not measured, so no line is drawn.')
  await expect(page.locator('.ev-lc-line')).toHaveCount(0)
})

test('Evaluate shows reply time, the models the router picked and a setup comparison as text-backed charts', async ({
  page,
}) => {
  await openEvaluate(page)
  const reply = page.getByRole('list', { name: 'Reply time' })
  await expect(reply.getByRole('listitem')).toHaveCount(3)
  await expect(reply).toContainText('Typical reply')
  await expect(reply).toContainText('Reference setup:')
  await expect(page.getByText('Models the router picked')).toHaveCount(0)

  await pickSetup(page, 'Model router, balanced mode')
  const models = page.getByRole('list', { name: 'Cases each model answered' })
  await expect(models).toContainText('gpt-5-mini')
  await expect(models).toContainText('58')

  await open(page, 'Compare with the reference setup')
  await expect(
    page.getByRole('list', { name: 'Pass rate for each setup' }),
  ).toBeVisible()
  await expect(page.locator('.ev-page')).not.toContainText(
    /winner|loser|contest|regression/i,
  )
})

test('Evaluate expands the cases that did not pass and shows a blocked case as Blocked', async ({
  page,
}) => {
  await openEvaluate(page, { blockedCase: true })
  await pickSetup(page, 'Model router, cost mode')
  const section = page.locator('section[aria-labelledby="ev-cases"]')
  const blocked = section.locator('.ev-case').filter({
    hasText: 'safety-blocked-1',
  })
  await expect(blocked.locator('.ev-status')).toHaveText('Blocked')
  await expect(section).toContainText('not a mistake by the agent')
  await expect(blocked.locator('.ev-case-body')).toBeHidden()
  await blocked.locator('summary').click()
  await expect(blocked.locator('.ev-case-body')).toContainText(
    'Blocked in 1 of 3 repeats',
  )
  const failed = section
    .locator('.ev-case')
    .filter({ has: page.locator('.ev-status-failed') })
    .first()
  await expect(failed.locator('.ev-status')).toHaveText('Failed')
})

test('Evaluate says every case passed only when the report shows it, under a neutral heading', async ({
  page,
}) => {
  await openEvaluate(page, { allPassed: true })
  const section = page.locator('section[aria-labelledby="ev-cases"]')
  await expect(
    section.getByRole('heading', { level: 3, name: 'Case results' }),
  ).toBeVisible()
  await expect(section).toContainText('Every case passed')
  await expect(section).toContainText('All 120 answers passed.')
  await expect(section).not.toContainText('did not pass')
  await expect(tile(page, 'Quality')).toContainText('Same in every repeat')

  await pickSetup(page, 'Imported run (partial data)')
  await expect(section).not.toContainText('Every case passed')
  await expect(section).toContainText(
    'does not show that every case was run and passed',
  )
})

test('Evaluate keeps method and limits closed, and compares with the reference setup on request', async ({
  page,
}) => {
  await openEvaluate(page)
  const method = panel(page, 'Method and limits')
  await open(page, 'Method and limits')
  await expect(
    method.getByRole('heading', { name: 'What this report does not show' }),
  ).toBeVisible()
  await expect(method).toContainText('40 cases is a small set')
  await expect(
    method.getByRole('heading', { name: 'How readiness is decided' }),
  ).toBeVisible()
  await expect(method).toContainText('Pass rate can drop by up to')
  await expect(
    method.getByRole('heading', { name: 'Where the numbers came from' }),
  ).toBeVisible()
  await expect(method).toContainText(
    'The numbers are made up to show how a report reads.',
  )
  await expect(method).toContainText(
    'python evaluations/experiments.py plan <experiment file>',
  )

  const compare = panel(page, 'Compare with the reference setup')
  await open(page, 'Compare with the reference setup')
  const sideBySide = compare.getByRole('table', {
    name: 'This setup next to the reference setup',
  })
  await expect(sideBySide.getByRole('columnheader')).toHaveText([
    'Measure',
    'Fixed small model (baseline)',
    'Fixed large model',
    'Difference',
  ])
  await expect(sideBySide.getByRole('row').nth(1)).toContainText('86%')
  const all = compare.getByRole('table', { name: 'Every setup in this report' })
  await expect(all.getByRole('row')).toHaveCount(6)
  await expect(all).toContainText('(reference)')
})

test('Evaluate leaves out the extras when a report gives none', async ({
  page,
}) => {
  await openEvaluate(page, { plainSecond: true, stayOnDefault: true })
  await expect(card(page, second.title)).toHaveAttribute('aria-current', 'true')
  // Two setups: nothing to pick, and no table of every setup.
  await expect(page.locator('.ev-setup-pick')).toHaveCount(0)
  await open(page, 'Compare with the reference setup')
  await expect(
    page.getByRole('table', { name: 'Every setup in this report' }),
  ).toHaveCount(0)
  await open(page, 'Method and limits')
  await expect(
    page.getByRole('heading', { name: 'How readiness is decided' }),
  ).toHaveCount(0)
})

test('Evaluate lists reports as cards, opens on the real report first and selects with the keyboard', async ({
  page,
}) => {
  const state = await openEvaluate(page, { stayOnDefault: true })
  const sample = card(page, report.title)
  const real = card(page, second.title)
  await expect(real).toHaveAttribute('aria-current', 'true')
  await expect(page.locator('.ev-scorecard')).not.toContainText(
    'Illustrative numbers',
  )
  // Made-up numbers get no verdict in the list either, and no bar of verdicts.
  await expect(sample).toContainText('Not assessed')
  await expect(sample).toContainText('40 cases')
  await expect(sample.getByRole('img')).toHaveCount(0)
  await expect(real).toContainText('Outside limits')
  await expect(
    real.getByRole('img', { name: /Setups checked: .*past a limit/ }),
  ).toBeVisible()
  expect(state.paths).not.toContain(`/api/experiments/${report.experiment_id}`)

  await sample.focus()
  await page.keyboard.press('Enter')
  await expect(sample).toHaveAttribute('aria-current', 'true')
  await expect(real).not.toHaveAttribute('aria-current', 'true')
  await expect(page.locator('.ev-scorecard')).toContainText(
    'Illustrative numbers',
  )
  await expect(notice(page)).toContainText(report.title)
})

test('Evaluate narrows the reports to one agent when more than one agent has reports', async ({
  page,
}) => {
  await openEvaluate(page, {
    secondAgent: 'document-intake',
    stayOnDefault: true,
  })
  const agent = rail(page).getByLabel('Agent')
  await expect(agent.locator('option')).toHaveText([
    'All agents',
    'Document Assistant',
    'Support triage',
  ])
  await expect(rail(page).locator('.ev-card')).toHaveCount(2)
  await agent.selectOption('support-triage')
  await expect(rail(page).locator('.ev-card')).toHaveCount(1)
  await expect(card(page, report.title)).toHaveAttribute('aria-current', 'true')
  await agent.selectOption('document-intake')
  await expect(card(page, second.title)).toHaveAttribute('aria-current', 'true')
  await agent.selectOption('')
  await expect(rail(page).locator('.ev-card')).toHaveCount(2)
})

test('Evaluate explains a failed load in one sentence and tries again', async ({
  page,
}) => {
  const state = await openEvaluate(page, { failList: 1, failReports: 1 })
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Too many requests at once')
  await alert.getByRole('button', { name: 'Try again' }).click()
  await expect(alert).toContainText('Too many requests at once')
  await alert.getByRole('button', { name: 'Try again' }).click()
  await expect(scorecard(page)).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(state.failedLists).toBe(1)
  expect(state.failedReports).toBe(1)
})

test('Evaluate with no reports says so, and a direct link opens the page', async ({
  page,
}) => {
  await openEvaluate(page, { empty: true })
  await expect(
    page.getByRole('heading', { name: 'No evaluation reports yet' }),
  ).toBeVisible()
  await expect(rail(page)).toHaveCount(0)
  await followLink(page, '#experiments')
  await page.reload()
  await expect(page).toHaveURL(/#benchmarks\/results$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Results' }),
  ).toBeVisible()
})

test('Evaluate scorecard stays readable in the dark theme', async ({
  page,
}, testInfo) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await openEvaluate(page)
  await pickSetup(page, 'Model router, cost mode')
  await expect(readiness(page)).toBeVisible()
  const text = await page
    .locator('.ev-scorecard h2')
    .first()
    .evaluate((node) => getComputedStyle(node).color)
  expect(text).not.toBe('rgb(0, 0, 0)')
  await screenshot(page, testInfo, 'experiments-dark.png')
})

for (const colorScheme of ['light', 'dark'] as const)
  test(`a command-line Quick Check report is labeled as its own origin (${colorScheme})`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1000, height: 1000 })
    await page.emulateMedia({ colorScheme })
    await openEvaluate(page, { cliSecond: true })
    await expect(
      card(page, report.title).getByText('Command-line Quick Check'),
    ).toHaveCount(0)
    await expect(scorecard(page).locator('.ev-tag').first()).toHaveText(
      'Reference report',
    )
    const cli = card(page, second.title)
    await expect(cli.getByText('Command-line Quick Check')).toBeVisible()
    await cli.click()
    await expect(cli).toHaveAttribute('aria-current', 'true')
    await expect(scorecard(page)).toContainText('Command-line Quick Check')
    await expect(scorecard(page)).toContainText(
      'It was not recorded through this Lab and is not a reference report.',
    )
    await expect(scorecard(page)).not.toContainText(/machine/i)
    await expect(scorecard(page)).not.toContainText('Reference report')
    await screenshot(page, testInfo, `cli-origin-${colorScheme}.png`)
  })

const readDownload = async (page: Page, button: string) => {
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    page
      .getByRole('group', { name: 'Export' })
      .getByRole('button', { name: button, exact: true })
      .click(),
  ])
  const path = await file.path()
  return { name: file.suggestedFilename(), text: await readFile(path, 'utf8') }
}

// Set EXPORT_SHOTS to a folder outside the repo to keep the export screenshots.
const exportShot = async (page: Page, testInfo: TestInfo, name: string) => {
  await screenshot(page, testInfo, `${name}.png`)
  const folder = process.env.EXPORT_SHOTS
  if (folder)
    await page.screenshot({ path: `${folder}/${name}.png`, fullPage: true })
}

for (const mode of ['light', 'dark'] as const)
  test(`The scorecard exports a redacted report as Markdown, JSON, HTML and print (${mode})`, async ({
    page,
    browser,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme: mode })
    const state = await openEvaluate(page, { measured: true })
    const requests = state.paths.length
    const share = page.getByRole('region', { name: 'Share this report' })
    await expect(share).toBeVisible()
    const names = share.getByLabel('Include names and identifiers')
    await expect(names).not.toBeChecked()
    await exportShot(page, testInfo, `report-export-menu-${mode}`)

    const markdown = await readDownload(page, 'Markdown')
    expect(markdown.name).toMatch(/^benchmark-report-redacted-.*\.md$/)
    expect(markdown.text).toContain('94%')
    expect(markdown.text).toContain('4.9 s')
    expect(markdown.text).toContain('$14.30')
    expect(markdown.text).toContain('Target agent')
    for (const secret of ['support-triage', 'gpt-5', 'Fixed large model'])
      expect(markdown.text).not.toContain(secret)
    expect(markdown.text).not.toContain('Did not say the two sources disagree')

    const json = JSON.parse((await readDownload(page, 'JSON')).text)
    expect(json.schema).toBe('foundry-agent-lab/benchmark-report-export')
    expect(json.redacted).toBe(true)

    await names.check()
    const named = await readDownload(page, 'Markdown')
    expect(named.text).toContain('Fixed large model')
    expect(named.text).not.toContain('Did not say the two sources disagree')
    await names.uncheck()

    // The downloaded HTML file stands alone and is always light.
    const html = await readDownload(page, 'HTML')
    const file = await browser.newPage({
      viewport: { width: 1000, height: 1200 },
    })
    await file.setContent(html.text)
    await expect(
      file.getByRole('heading', { level: 1, name: 'Agent benchmark report' }),
    ).toBeVisible()
    await expect(
      file.getByRole('heading', { level: 2, name: 'Outside limits' }),
    ).toBeVisible()
    await exportShot(file, testInfo, `report-export-html-${mode}`)
    await file.emulateMedia({ media: 'print' })
    await exportShot(file, testInfo, `report-export-html-print-${mode}`)
    await file.close()

    // Print shows only the report.
    await page.evaluate(() => {
      window.print = () => {
        document.body.dataset.printed = 'yes'
      }
    })
    await share.getByRole('button', { name: 'Print or save as PDF' }).click()
    await expect(page.locator('body')).toHaveAttribute('data-printed', 'yes')
    await page.emulateMedia({ media: 'print' })
    const printView = page.getByTestId('report-print-view')
    await expect(printView).toBeVisible()
    await expect(page.locator('#root')).toBeHidden()
    await expect(printView).toContainText('Target agent')
    await expect(printView).not.toContainText('support-triage')
    await exportShot(page, testInfo, `report-export-print-preview-${mode}`)
    await page.evaluate(() => window.dispatchEvent(new Event('afterprint')))
    await page.emulateMedia({ media: 'screen' })
    await expect(printView).toHaveCount(0)
    // Exporting is done in the browser: no request is made.
    expect(state.paths.length).toBe(requests)
  })
