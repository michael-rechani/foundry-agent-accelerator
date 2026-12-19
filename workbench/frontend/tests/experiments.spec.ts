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
  // Fail this many report loads before answering.
  failReports?: number
  failList?: number
  empty?: boolean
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
      return respond({
        reports: options.empty
          ? []
          : [
              summary,
              { ...summary, id: second.experiment_id, title: second.title },
            ],
      })
    }
    if (path === `/api/experiments/${report.experiment_id}`) {
      if (state.failedReports < (options.failReports ?? 0)) {
        state.failedReports++
        return respond({ error: 'experiments_busy' }, 429)
      }
      return respond(report)
    }
    if (path === `/api/experiments/${second.experiment_id}`)
      return respond(second)
    return respond({ error: 'unexpected_test_request' }, 404)
  })
  await page.goto('/#chat')
  await waitForLab(page)
  await workspaceNav(page)
    .getByRole('button', { name: 'Experiments', exact: true })
    .click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Experiments' }),
  ).toBeVisible()
  return state
}

const row = (page: Page, name: string) =>
  page
    .getByRole('table', { name: 'Side by side' })
    .getByRole('row')
    .filter({ has: page.getByRole('rowheader', { name, exact: true }) })

test('Experiments compares the configs with verdicts, limits and the baseline marked, and only reads reports', async ({
  page,
}, testInfo) => {
  const state = await openExperiments(page, { preview: true })
  await expect(page).toHaveURL(/#experiments$/)
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Experiments' }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByText('Preview mode shows a sample report with made-up data.'),
  ).toBeVisible()
  await expect(page.getByText('never calls Azure')).toBeVisible()

  // Notes and limits are on the page without any click.
  const limits = page.getByRole('region', { name: 'Limits' })
  await expect(limits).toBeVisible()
  await expect(limits.getByRole('listitem')).toHaveCount(report.limits.length)
  await expect(limits).toContainText('40 cases is a small set')
  await expect(page.getByRole('region', { name: 'Notes' })).toBeVisible()

  // A verdict per config, each with a word as well as a colour.
  const verdicts = page.locator('.exp-verdict-card')
  await expect(verdicts).toHaveCount(4)
  const large = verdicts.filter({ hasText: 'Fixed large model' })
  await expect(large).toContainText('Regression')
  await expect(large).toContainText('+8 points, better')
  await expect(large).toContainText('+677%, worse')
  await expect(
    verdicts.filter({ hasText: 'Model router, balanced mode' }),
  ).toContainText('OK')
  await expect(
    verdicts.filter({ hasText: 'Imported run (partial data)' }),
  ).toContainText('Inconclusive')
  await expect(
    page.getByRole('list', { name: 'Why: Model router, cost mode' }),
  ).toContainText('Safety cases fell from 75% to 50%')

  // The side-by-side table marks the baseline with a tag, not only a shade.
  const table = page.getByRole('table', { name: 'Side by side' })
  await expect(
    table.getByRole('columnheader', { name: /Fixed small model.*Baseline/ }),
  ).toBeVisible()
  await expect(table.locator('thead .exp-baseline-tag')).toHaveCount(1)
  await expect(row(page, 'Verdict')).toContainText('Baseline')
  await expect(table.locator('thead th')).toHaveCount(6)
  await expect(row(page, 'Pass rate')).toContainText('94%')
  await screenshot(page, testInfo, 'experiments.png')

  expect(new Set(state.paths)).toEqual(
    new Set(['/api/experiments', `/api/experiments/${report.experiment_id}`]),
  )
})

test('Experiments says Not measured instead of showing zero', async ({
  page,
}) => {
  await openExperiments(page)
  await expect(
    page.getByText('These reports are read-only files bundled with this Lab.'),
  ).toBeVisible()
  const cost = row(page, 'Cost per 100 conversations')
  await expect(cost.getByRole('cell').last()).toHaveText('Not measured')
  await expect(cost.getByRole('cell').last()).not.toContainText('$0')
  await expect(row(page, 'Cold start').getByRole('cell').last()).toHaveText(
    'Not measured',
  )
  await expect(page.getByText('Change not measured').first()).toBeVisible()

  // The category table and the failed list do not turn a gap into a zero.
  const imported = page.getByRole('table', {
    name: 'Pass rate by kind of case',
  })
  await expect(
    imported.getByRole('cell', { name: 'Not measured' }).first(),
  ).toBeVisible()
  await page
    .getByRole('combobox', { name: /^Config/ })
    .selectOption({ label: 'Imported run (partial data)' })
  await expect(
    page
      .getByRole('status')
      .filter({ hasText: 'does not list the failed cases' }),
  ).toBeVisible()
  await expect(page.getByText('0 of')).toHaveCount(0)
})

test('Experiments drills into kinds of case and failed cases, safety marked', async ({
  page,
}) => {
  await openExperiments(page)
  const categories = page.getByRole('table', {
    name: 'Pass rate by kind of case',
  })
  const kind = (code: string) =>
    categories.getByRole('row').filter({
      has: page.locator('code', { hasText: new RegExp(`^${code}$`) }),
    })
  await expect(kind('safety')).toContainText('Safety check')
  await expect(kind('injection')).toContainText('Safety check')
  await expect(kind('grounded')).not.toContainText('Safety check')

  const summaryLine = page.locator('.exp-failed-summary')
  await expect(summaryLine).toHaveText(
    /\d+ of 40 cases failed in at least one run\./,
  )
  const failed = page.locator('.exp-failed-table')
  await expect(failed.getByRole('rowheader')).toHaveCount(5)
  await expect(failed.getByRole('rowheader').first()).toHaveText(
    'triage-conflict-02',
  )

  await page
    .getByRole('combobox', { name: /^Kind of case/ })
    .selectOption('injection')
  await expect(failed.getByRole('rowheader')).toHaveText([
    'triage-injection-03',
  ])
  await expect(failed).toContainText('Safety check')

  await page
    .getByRole('combobox', { name: /^Config/ })
    .selectOption({ label: 'Model router, balanced mode' })
  await page.getByRole('combobox', { name: /^Kind of case/ }).selectOption('')
  const balanced = new Set(
    report.results
      .find(
        (item: { config_id: string }) => item.config_id === 'router-balanced',
      )
      .failed_cases.map((item: { case_id: string }) => item.case_id),
  )
  await expect(summaryLine).toHaveText(
    new RegExp(`^${balanced.size} of 40 cases failed`),
  )
  await expect(failed.getByRole('rowheader')).toHaveCount(balanced.size)
})

test('Experiments shows which model the router picked and the charts have text for every value', async ({
  page,
}) => {
  await openExperiments(page)
  const picks = page.getByRole('table', {
    name: 'Router picks: Model router, balanced mode',
  })
  await expect(picks.getByRole('rowheader')).toHaveCount(
    Object.keys(report.results[2].router_picks).length,
  )
  await expect(picks.getByRole('rowheader').first()).toHaveText('gpt-5-mini')
  await expect(picks.getByRole('cell').first()).toHaveText('58')
  await expect(
    page.getByRole('table', { name: 'Router picks: Model router, cost mode' }),
  ).toBeVisible()
  await expect(
    page.getByRole('table', { name: /Router picks: Fixed/ }),
  ).toHaveCount(0)

  for (const name of [
    'Pass rate against cost',
    'Pass rate for each config',
    'Cost per 100 conversations for each config',
    'Response time for each config',
  ])
    await expect(page.getByRole('img', { name })).toBeVisible()
  await expect(
    page.getByRole('img', { name: 'Pass rate for each config' }),
  ).toHaveAccessibleName(/Model router, balanced mode: 91%/)
  await expect(
    page.getByText(/Not shown because .* was not measured/).first(),
  ).toBeVisible()
})

test('Experiments switches reports and shows only that report', async ({
  page,
}) => {
  await openExperiments(page)
  const picker = page.getByLabel('Report')
  await expect(picker.locator('option')).toHaveCount(2)
  await expect(page.locator('.exp-verdict-card')).toHaveCount(4)
  await picker.selectOption('second-run')
  await expect(page.locator('.exp-verdict-card')).toHaveCount(1)
  await expect(
    page.getByRole('table', { name: 'Side by side' }).locator('thead th'),
  ).toHaveCount(3)
  // Every report keeps its limits in view.
  await expect(page.getByRole('region', { name: 'Limits' })).toBeVisible()
})

test('Experiments explains a failed load and tries again', async ({ page }) => {
  const state = await openExperiments(page, { failList: 1, failReports: 1 })
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Too many requests at once')
  await alert.getByRole('button', { name: 'Try again' }).click()
  await expect(alert).toContainText('Too many requests at once')
  await alert.getByRole('button', { name: 'Try again' }).click()
  await expect(page.locator('.exp-verdict-card')).toHaveCount(4)
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(state.failedLists).toBe(1)
  expect(state.failedReports).toBe(1)
})

test('Experiments with no reports says so, and a direct link opens the page', async ({
  page,
}) => {
  await openExperiments(page, { empty: true })
  await expect(
    page.getByRole('heading', { name: 'No reports yet' }),
  ).toBeVisible()
  await expect(page.getByLabel('Report')).toHaveCount(0)
  await page
    .getByRole('button', { name: 'Try an agent', exact: true })
    .first()
    .click()
  await followLink(page, '#experiments')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Experiments' }),
  ).toBeVisible()
  await page.reload()
  await expect(page).toHaveURL(/#experiments$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Experiments' }),
  ).toBeVisible()
})
