import { expect, test } from '@playwright/test'
import { guidedReview } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import {
  followLink,
  openAgentLibrary,
  waitForLab,
  workspaceNav,
} from './helpers/navigation'

test('the Lab opens on Evaluate, with Evaluate, Agent library and Troubleshoot in the sidebar', async ({
  page,
}) => {
  await openWorkspace(page)
  await page.goto('/')
  await waitForLab(page)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
  await expect(workspaceNav(page).getByRole('button')).toContainText([
    'Evaluate',
    'Agent library',
    'Troubleshoot',
  ])
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Evaluate', exact: true }),
  ).toHaveAttribute('aria-current', 'page')
  await page.goto('/#start')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeVisible()
})

test('Evaluate has Experiments and Performance & pricing tabs', async ({
  page,
}) => {
  await openWorkspace(page)
  await followLink(page, '#experiments')
  const tabs = page.getByRole('navigation', { name: 'Evaluate' })
  await expect(
    tabs.getByRole('button', { name: 'Experiments' }),
  ).toHaveAttribute('aria-current', 'page')
  await tabs.getByRole('button', { name: 'Performance & pricing' }).click()
  await expect(page).toHaveURL(/#performance$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Performance & pricing' }),
  ).toBeVisible()
})

const savedReport = {
  id: 'support-router-vs-gpt-4-1',
  title: 'Router or a pinned model?',
  created_at: '2026-12-19T09:00:00Z',
  mode: 'live',
  case_count: 5,
  config_count: 2,
  baseline_label: 'model-router (default)',
  verdicts: { regression: 1 },
  agents: [guidedReview.id],
}

test('the Agent library lists each agent as a catalog row, with Evaluate only where a report exists', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  await page.route('**/api/experiments', (route) =>
    route.fulfill({ json: { reports: [savedReport] } }),
  )
  await page.route('**/api/experiments/*', (route) => route.abort('failed'))
  await openAgentLibrary(page)
  await expect(page).toHaveURL(/#library$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Agent library' }),
  ).toBeVisible()
  await expect(
    page.getByText('Chat with an agent, or evaluate it in an experiment.'),
  ).toBeVisible()
  const rows = page.getByRole('list', { name: 'Agents' }).getByRole('listitem')
  const row = rows.filter({ hasText: guidedReview.label })
  await expect(row).toBeVisible()
  await expect(row.locator('.library-kind')).toContainText(
    /Hosted agent|Prompt agent/,
  )
  await expect(
    row.getByRole('button', {
      name: `Evaluate ${guidedReview.label} in an experiment`,
    }),
  ).toBeVisible()
  // An agent that no report tests has no Evaluate button, and neither does Auto-Route.
  const evaluate = page
    .getByRole('list', { name: 'Agents' })
    .getByRole('button', { name: /^Evaluate / })
  await expect(evaluate).toHaveCount(1)

  await row.getByRole('button', { name: /^Chat with / }).click()
  await expect(page).toHaveURL(/#chat$/)
  await expect(page.locator('.agent-picker')).toContainText(guidedReview.label)
  expect(state.requests).toEqual([])
})

test('the Evaluate action opens the first report that includes that agent, filtered to it', async ({
  page,
}) => {
  await openWorkspace(page)
  const other = {
    ...savedReport,
    id: 'other-agent-run',
    title: 'Another agent',
    agents: ['other-agent'],
  }
  await page.route('**/api/experiments', (route) =>
    route.fulfill({ json: { reports: [other, savedReport] } }),
  )
  const requested: string[] = []
  await page.route('**/api/experiments/*', (route) => {
    requested.push(new URL(route.request().url()).pathname)
    return route.abort('failed')
  })
  await openAgentLibrary(page)
  await page
    .getByRole('list', { name: 'Agents' })
    .getByRole('button', { name: /^Evaluate / })
    .click()
  await expect(page).toHaveURL(/#experiments$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Evaluate' }),
  ).toBeFocused()
  expect(requested).toContain(`/api/experiments/${savedReport.id}`)
  expect(requested).not.toContain(`/api/experiments/${other.id}`)
  await expect(page.getByLabel('Agent', { exact: true })).toHaveValue(
    guidedReview.id,
  )
  await expect(page.getByRole('navigation', { name: 'Evaluate' })).toBeVisible()
})

test('the Agent library hides Evaluate when there are no reports', async ({
  page,
}) => {
  await openWorkspace(page)
  await page.route('**/api/experiments', (route) =>
    route.fulfill({ json: { reports: [] } }),
  )
  await openAgentLibrary(page)
  await expect(
    page.getByRole('list', { name: 'Agents' }).getByRole('listitem'),
  ).not.toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Evaluate / })).toHaveCount(0)
})
