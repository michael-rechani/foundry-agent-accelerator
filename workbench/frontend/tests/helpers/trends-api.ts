// A deterministic response for `GET /api/evaluate/trends`, for unit tests and for Playwright route mocks.
// It has no browser or test-runner imports so both can use it.

export const FIXTURE_NOW = '2025-06-30T12:00:00.000Z'
const HOUR = 3_600_000
const DAY = 24 * HOUR

export type FixturePoint = {
  runId: string
  finishedAt: string
  agent: string
  testSet: string
  origin: 'lab' | 'cli' | 'reference'
  cases: number
  plannedCases: number | null
  completion: 'complete' | 'partial' | 'unknown'
  hasReport: boolean
  passRate: number | null
  typicalReplyMs: number | null
  slowReplyMs: number | null
  costPer100: number | null
  blocked: number
  // Optional, as from a server before errors were counted apart.
  errored?: number | null
  scoring?: 'current' | 'legacy'
  inconclusive?: boolean
  // Optional, as from a server before setups and answer counts were recorded.
  model?: string | null
  instructionsVersion?: string | null
  datasetFingerprint?: string | null
  scored?: number | null
  passed?: number | null
}

export type FixtureResponse = {
  source: 'lab' | 'telemetry'
  telemetryStatus?: 'not_configured' | 'unavailable' | 'connected'
  asOf: string
  agents: string[]
  points: FixturePoint[]
}

type Options = {
  agent?: string
  testSet?: string
  origin?: 'lab' | 'cli' | 'reference'
  // How many runs, spread evenly over `spanDays` ending a day before the anchor.
  runs?: number
  spanDays?: number
  // Runs at these positions (0 is the oldest) leave every measure empty except the case count.
  unmeasured?: number[]
}

// Reference runs are <experiment id>:<setup id>; Lab runs are lab-run-<14 digits>-<6 hex>.
function runIdFor(
  origin: 'lab' | 'cli' | 'reference',
  agent: string,
  index: number,
) {
  if (origin === 'cli') return `quick-check-${agent}-${index + 1}`
  if (origin === 'reference')
    return `${agent}-report-${String(index + 1).padStart(3, '0')}:large-fixed`
  const stamp = `202506${String(index + 1).padStart(2, '0')}120000`
  return `lab-run-${stamp}-${index.toString(16).padStart(6, '0')}`
}

// A slow, gentle improvement with a little repeatable wobble, so charts have something to show.
export function fixturePoints(options: Options = {}): FixturePoint[] {
  const {
    agent = 'support-agent',
    testSet = 'everyday-questions',
    origin = 'reference',
    runs = 12,
    spanDays = 28,
    unmeasured = [],
  } = options
  const end = Date.parse(FIXTURE_NOW) - DAY
  return Array.from({ length: runs }, (_, index) => {
    const at =
      runs === 1
        ? end
        : end - ((runs - 1 - index) / (runs - 1)) * spanDays * DAY
    const wobble = ((index * 7) % 5) - 2
    const empty = unmeasured.includes(index)
    return {
      runId: runIdFor(origin, agent, index),
      finishedAt: new Date(at).toISOString(),
      agent,
      testSet,
      origin,
      cases: 40,
      plannedCases: 40,
      completion: 'complete',
      hasReport: true,
      passRate: empty
        ? null
        : Math.min(1, 0.86 + index * 0.006 + wobble * 0.004),
      typicalReplyMs: empty ? null : 1400 - index * 18 + wobble * 30,
      slowReplyMs: empty ? null : 3800 - index * 40 + wobble * 90,
      costPer100: empty ? null : 1.9 - index * 0.012 + wobble * 0.02,
      blocked: empty ? 0 : index % 4 === 0 ? 1 : 0,
    }
  })
}

export function fixtureTrends(
  points: FixturePoint[] = fixturePoints(),
  source: 'lab' | 'telemetry' = 'lab',
): FixtureResponse {
  const sorted = [...points].sort((a, b) =>
    a.finishedAt.localeCompare(b.finishedAt),
  )
  return {
    source,
    asOf: FIXTURE_NOW,
    agents: [...new Set(sorted.map((point) => point.agent))],
    points: sorted,
  }
}
