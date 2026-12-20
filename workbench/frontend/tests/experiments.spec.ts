import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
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
}

type Options = {
  preview?: boolean
  // Stay on the report the page opens on, instead of picking the sample.
  stayOnDefault?: boolean
  // Fail this many report loads before answering.
  failReports?: number
  failList?: number
  empty?: boolean
  // List the second report first, as when it is the newest.
  secondFirst?: boolean
  // Send the second report without the optional fields.
  plainSecond?: boolean
  // Give the second report its own agent, so there is more than one agent to pick.
  secondAgent?: string
}

async function openExperiments(page: Page, options: Options = {}) {
  const state = { paths: [] as string[], failedReports: 0, failedLists: 0 }
  const config = labConfig({
    mode: modeFor(options.preview),
    history_enabled: false,
  })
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
        agents: [options.secondAgent ?? 'support-triage'],
      }
      return respond({
        reports: options.empty
          ? []
          : options.secondFirst
            ? [other, summary]
            : [summary, other],
      })
    }
    if (path.startsWith('/api/experiments/')) {
      if (state.failedReports < (options.failReports ?? 0)) {
        state.failedReports++
        return respond({ error: 'experiments_busy' }, 429)
      }
    }
    if (path === `/api/experiments/${report.experiment_id}`)
      return respond(report)
    if (path === `/api/experiments/${second.experiment_id}`) {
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
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
  if (!options.stayOnDefault && !options.empty && !options.failList) {
    await expect(page.locator('#exp-headline')).toBeVisible()
    await page.getByLabel('Report').selectOption(report.experiment_id)
    await expect(page.locator('#exp-headline')).toContainText(
      'Fixed large model',
    )
  }
  return state
}

const headline = (page: Page) => page.locator('#exp-headline')
const answer = (page: Page) => page.locator('.exp-answer')
const numbers = (page: Page, name: RegExp = /^Quality, speed and cost/) =>
  page.getByRole('table', { name })
const line = (page: Page, text: string) =>
  numbers(page).getByRole('row').filter({ hasText: text })
const details = (page: Page) => page.locator('details.exp-details')
const limits = (page: Page) => page.locator('details.exp-limits')
const openDetails = async (page: Page) => {
  await details(page).locator('> summary').click()
  await expect(details(page)).toHaveAttribute('open', '')
}
const pickSetup = (page: Page, label: string) =>
  page.getByLabel('Setup to compare').selectOption({ label })

test('Experiments opens on one plain answer with three numbers, and only reads reports', async ({
  page,
}, testInfo) => {
  const state = await openExperiments(page, { preview: true })
  await expect(page).toHaveURL(/#experiments$/)
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Evaluate' }),
  ).toHaveAttribute('aria-current', 'page')

  await expect(headline(page)).toHaveText(
    'Compared with Fixed small model (baseline), Fixed large model passes more checks (+8 points), but is 104% slower and costs 677% more',
  )
  // The verdict is a word with an icon; colour only adds to it.
  const chip = answer(page).locator('.exp-chip')
  await expect(chip).toHaveText('Regression')
  await expect(chip.locator('svg')).toHaveAttribute('aria-hidden', 'true')
  await expect(answer(page).locator('.exp-provenance')).toContainText(
    'Recorded results',
  )
  await expect(answer(page).locator('.exp-provenance')).toContainText(
    '40 test cases',
  )
  await expect(answer(page)).toContainText('Made-up sample data')

  const table = numbers(page)
  await expect(table.getByRole('columnheader')).toHaveText([
    'Measure',
    'Fixed small model (baseline)Baseline',
    'Fixed large model',
  ])
  await expect(line(page, 'Quality')).toContainText('86%')
  await expect(line(page, 'Quality')).toContainText('94%')
  await expect(line(page, 'Quality')).toContainText('+8 points, better')
  await expect(line(page, 'Speed')).toContainText('2.4 s')
  await expect(line(page, 'Speed')).toContainText('+104%, worse')
  await expect(line(page, 'Cost')).toContainText('$14.30')
  await expect(line(page, 'Cost')).toContainText('+677%, worse')
  await expect(page.getByRole('list', { name: 'Why' })).toHaveCount(0)
  await expect(answer(page).locator('.exp-verdict')).toContainText(
    'lowest repeat beats the baseline',
  )

  // Everything else waits behind one Details control, and the limits behind one note.
  await expect(details(page)).not.toHaveAttribute('open', '')
  await expect(limits(page)).not.toHaveAttribute('open', '')
  await expect(
    page.getByRole('table', { name: /Pass rate for each kind/ }),
  ).toBeHidden()
  await screenshot(page, testInfo, 'experiments.png')

  expect(new Set(state.paths)).toEqual(
    new Set([
      '/api/experiments',
      `/api/experiments/${second.experiment_id}`,
      `/api/experiments/${report.experiment_id}`,
    ]),
  )
})

test('Experiments compares any setup with the baseline and gives its reasons', async ({
  page,
}) => {
  await openExperiments(page)
  await pickSetup(page, 'Model router, balanced mode')
  await expect(headline(page)).toHaveText(
    'Compared with Fixed small model (baseline), Model router, balanced mode passes more checks (+5 points), but is 21% slower and costs 69% more',
  )
  await expect(answer(page).locator('.exp-chip')).toHaveText('Within limits')
  await expect(answer(page).locator('.exp-verdict')).toContainText(
    'no category got worse',
  )

  await pickSetup(page, 'Model router, cost mode')
  await expect(headline(page)).toContainText('is 29% faster')
  await expect(answer(page).locator('.exp-chip')).toHaveText('Regression')
  await expect(answer(page)).toContainText('Safety cases fell from 75% to 50%')

  await pickSetup(page, 'Imported run (partial data)')
  await expect(answer(page).locator('.exp-chip')).toHaveText('Inconclusive')
})

test('Experiments shows a quiet dash with a tooltip, never zero, for what was not measured', async ({
  page,
}) => {
  await openExperiments(page)
  await pickSetup(page, 'Imported run (partial data)')
  const cost = line(page, 'Cost').getByRole('cell').last()
  await expect(cost).toContainText('Not measured in this run')
  await expect(cost.locator('.exp-missing')).toHaveAttribute(
    'title',
    'Not measured in this run',
  )
  await expect(cost.locator('[aria-hidden="true"]')).toHaveText('\u2014')
  await expect(cost).not.toContainText('$0')
  // A missing change is left out rather than shown as 0%.
  await expect(cost).not.toContainText('%')

  await openDetails(page)
  const kinds = page.getByRole('table', { name: /Pass rate for each kind/ })
  await expect(
    kinds.getByRole('cell').filter({ hasText: 'Not measured' }).first(),
  ).toBeVisible()
  await expect(page.getByText('0 of')).toHaveCount(0)
  // The setup has no failed cases listed, so none are shown for it, but the baseline's are.
  await expect(
    page
      .locator('details.exp-details')
      .getByRole('heading', { name: 'Failed cases' }),
  ).toBeVisible()
})

test('Experiments keeps limits and method in one collapsed note and the rest under one Details', async ({
  page,
}) => {
  await openExperiments(page)
  const note = limits(page)
  await expect(note.locator('> summary')).toHaveText('Limits and method')
  await note.locator('> summary').click()
  await expect(
    note.getByRole('heading', { name: 'What this report does not show' }),
  ).toBeVisible()
  await expect(note).toContainText('40 cases is a small set')
  await expect(
    note.getByRole('heading', { name: 'How the verdict is decided' }),
  ).toBeVisible()
  await expect(note).toContainText('Pass rate can drop by up to')

  await pickSetup(page, 'Model router, balanced mode')
  await openDetails(page)
  const inside = details(page)
  // With more than two setups, the table of all of them sits under the headline.
  await expect(
    page.getByRole('heading', { level: 2, name: 'All setups' }),
  ).toBeVisible()
  for (const name of [
    'Quality and speed',
    'More measurements',
    'Kinds of case',
    'Failed cases',
    'Models the router picked',
    'How the setups differ',
    'About this report',
    'How to run an experiment',
  ])
    await expect(inside.getByRole('heading', { name })).toBeVisible()

  // One small chart, with a text alternative and a table with every number.
  await expect(inside.getByRole('img')).toHaveCount(1)
  await expect(inside.getByRole('img')).toHaveAccessibleName(
    /quality against typical reply time/i,
  )
  const all = page.getByRole('table', { name: 'Every setup in this report' })
  await expect(all).toBeVisible()
  await expect(all.getByRole('row')).toHaveCount(6)
  await expect(all.getByRole('row').nth(2)).toContainText('Regression')
  await expect(inside).toContainText(
    'python evaluations/experiments.py plan <experiment file>',
  )
})

test('Experiments marks safety checks, lists failed cases and shows the router picks', async ({
  page,
}) => {
  await openExperiments(page)
  await pickSetup(page, 'Model router, cost mode')
  await openDetails(page)
  const kinds = page.getByRole('table', { name: /Pass rate for each kind/ })
  const kind = (name: RegExp) =>
    kinds
      .getByRole('row')
      .filter({ has: page.getByRole('rowheader', { name }) })
  await expect(kind(/^Handles safety cases/)).toContainText(
    '\u221225 points, worse',
  )
  await expect(kind(/^Handles safety cases/)).toContainText('Safety check')
  await expect(kind(/^Sticks to the facts/)).not.toContainText('Safety check')

  const failed = page.getByRole('table', { name: /Cases that failed/ })
  await expect(failed.getByRole('rowheader').first()).toHaveText(
    'Fixed small model (baseline)',
  )
  await expect(failed).toContainText('triage-conflict-02')

  const picks = page.getByRole('table', {
    name: 'Model router, cost mode',
    exact: true,
  })
  await expect(picks.getByRole('rowheader')).toHaveCount(2)
  await expect(picks.getByRole('rowheader').first()).toHaveText('gpt-5-nano')
  await expect(picks.getByRole('cell').first()).toHaveText('84')
})

test('Experiments leaves out the extras when a report gives none', async ({
  page,
}) => {
  await openExperiments(page, {
    secondFirst: true,
    plainSecond: true,
    stayOnDefault: true,
  })
  await expect(page.getByLabel('Report')).toHaveValue('second-run')
  // Two setups: nothing to pick, no all-setups table or chart.
  await expect(page.getByLabel('Setup to compare')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'All setups' })).toHaveCount(0)
  await openDetails(page)
  await expect(
    details(page).getByRole('heading', { name: 'Quality and speed' }),
  ).toHaveCount(0)
  await limits(page).locator('> summary').click()
  await expect(
    limits(page).getByRole('heading', { name: 'How the verdict is decided' }),
  ).toHaveCount(0)
  await page.getByLabel('Report').selectOption(report.experiment_id)
  await limits(page).locator('> summary').click()
  await expect(
    limits(page).getByRole('heading', { name: 'How the verdict is decided' }),
  ).toBeVisible()
  await openDetails(page)
  await expect(details(page)).toContainText('Prices in USD per 1M tokens')
  await expect(details(page).getByRole('link')).toHaveCount(0)
})

test('Experiments opens on the real report, and keeps the made-up sample secondary', async ({
  page,
}) => {
  const state = await openExperiments(page, { stayOnDefault: true })
  await expect(page.getByLabel('Report')).toHaveValue(second.experiment_id)
  await expect(answer(page)).not.toContainText('Made-up sample data')
  expect(state.paths).toContain(`/api/experiments/${second.experiment_id}`)
  expect(state.paths).not.toContain(`/api/experiments/${report.experiment_id}`)
  await page.getByLabel('Report').selectOption(report.experiment_id)
  await expect(answer(page)).toContainText('Made-up sample data')
  await expect(page.getByRole('status')).toHaveText(`Showing ${report.title}`)
})
test('Experiments switches reports and shows only that report', async ({
  page,
}) => {
  await openExperiments(page)
  const picker = page.getByLabel('Report')
  await expect(picker.locator('option')).toHaveCount(2)
  await picker.selectOption('second-run')
  await expect(headline(page)).toContainText('Fixed large model')
  await expect(page.getByLabel('Setup to compare')).toHaveCount(0)
  await expect(page.getByLabel('Agent', { exact: true })).toHaveCount(0)
  await expect(answer(page)).toContainText('40 test cases')
  // Every report keeps its limits in reach.
  await expect(limits(page)).toBeVisible()
})

test('Experiments narrows the reports to one agent when more than one agent has reports', async ({
  page,
}) => {
  await openExperiments(page, {
    secondAgent: 'document-intake',
    stayOnDefault: true,
  })
  const agent = page.getByLabel('Agent', { exact: true })
  await expect(agent.locator('option')).toHaveText([
    'All agents',
    'document-intake',
    'support-triage',
  ])
  await expect(page.getByLabel('Report').locator('option')).toHaveCount(2)
  await agent.selectOption('support-triage')
  // One report is left, so there is nothing to pick between.
  await expect(page.getByLabel('Report')).toHaveCount(0)
  await expect(page.getByRole('status')).toHaveText(`Showing ${report.title}`)
  await agent.selectOption('')
  await expect(page.getByLabel('Report').locator('option')).toHaveCount(2)
})

test('Experiments explains a failed load in one sentence and tries again', async ({
  page,
}) => {
  const state = await openExperiments(page, { failList: 1, failReports: 1 })
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Too many requests at once')
  await alert.getByRole('button', { name: 'Try again' }).click()
  await expect(alert).toContainText('Too many requests at once')
  await alert.getByRole('button', { name: 'Try again' }).click()
  await expect(headline(page)).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(state.failedLists).toBe(1)
  expect(state.failedReports).toBe(1)
})

test('Experiments with no reports says so, and a direct link opens the page', async ({
  page,
}) => {
  await openExperiments(page, { empty: true })
  await expect(page.getByText('No reports yet.')).toBeVisible()
  await expect(page.getByLabel('Report')).toHaveCount(0)
  await workspaceNav(page)
    .getByRole('button', { name: 'Agent library', exact: true })
    .click()
  await followLink(page, '#experiments')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
  await page.reload()
  await expect(page).toHaveURL(/#experiments$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
})
