import { readFile } from 'node:fs/promises'
import type { Page } from '@playwright/test'

type Run = { id: string }
type Fixture = Record<
  'runs' | 'matched' | 'inconclusive' | 'three' | 'mismatch',
  { runs: Run[] } & Record<string, unknown>
>

export const comparisons: Fixture = JSON.parse(
  await readFile(
    new URL('../fixtures/comparisons.json', import.meta.url),
    'utf8',
  ),
)

type Scenario = 'matched' | 'inconclusive' | 'three' | 'mismatch'

// The fixture responses, written from the real route by workbench/tests/test_experiment_compare.py,
// served by which runs were picked.
export function scenarioFor(ids: string[]): Scenario | null {
  for (const name of [
    'matched',
    'inconclusive',
    'three',
    'mismatch',
  ] as const) {
    const runs = comparisons[name].runs.map((run) => run.id)
    if (runs.length === ids.length && runs.every((id) => ids.includes(id)))
      return name
  }
  return null
}

export async function mockComparisons(
  page: Page,
  options: {
    runs?: unknown
    // Hold the run list until release() is called.
    holdRuns?: boolean
    failRunsOnce?: boolean
    holdComparison?: boolean
    // Changes the saved comparison before it is served.
    edit?: (response: (typeof comparisons)[Scenario]) => void
  } = {},
) {
  const state = {
    requests: [] as URL[],
    runRequests: 0,
    release: () => {},
  }
  const held = new Promise<void>((resolve) => {
    state.release = resolve
  })
  await page.route('**/api/comparisons**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/comparisons/runs') {
      state.runRequests++
      if (options.holdRuns) await held
      if (options.failRunsOnce && state.runRequests === 1)
        return route.fulfill({
          status: 503,
          json: {
            error: 'evaluation_store_unavailable',
            message: 'Saved evaluation reports are temporarily unavailable.',
          },
        })
      return route.fulfill({ json: options.runs ?? comparisons.runs })
    }
    state.requests.push(url)
    if (options.holdComparison) await held
    const name = scenarioFor(
      (url.searchParams.get('ids') ?? '').split(',').filter(Boolean),
    )
    if (!name)
      return route.fulfill({
        status: 404,
        json: { error: 'experiment_not_found' },
      })
    const response = structuredClone(comparisons[name])
    options.edit?.(response)
    return route.fulfill({ json: response })
  })
  return state
}
