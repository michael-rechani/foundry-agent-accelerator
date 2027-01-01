import { useId, useState } from 'react'
import { viewHashes, type View } from '../navigation'
import {
  useEvaluateRun,
  useEvaluateStatus,
  useFoundryAgents,
  useSavedRuns,
} from '../evaluate-client'
import {
  isFinal,
  repeatCount,
  stateWords,
  usdApprox,
  type SavedRun,
} from '../evaluate'
import { dateLabel } from '../experiments'
import { formatPercent } from '../format-percent.ts'
import { agentDisplayName, placeTags } from '../agent-names.ts'
import { FirstRunGuide, type StartTest } from './FirstRunGuide'
import { latestFinished, passRateChange } from './first-run'
import { useCompareRuns } from './compare/ComparePage'
import { compareLink } from './compare/compare-link'
import { testSetGroups, type CompareRun } from './compare/compare-model'
import { firstView } from './compare/compare-tests'
import './benchmarks.css'

const steps = [
  { view: 'connect', label: 'Connect' },
  { view: 'configure', label: 'Configure' },
  { view: 'evaluate', label: 'Run' },
] as const

// Shown only while setting up a new benchmark.
export function BenchmarkSteps({ view }: { view: View }) {
  return (
    <nav className="benchmark-nav" aria-label="New benchmark steps">
      <div className="benchmark-width">
        <ol className="benchmark-steps">
          {steps.map((step, index) => (
            <li key={step.view}>
              <a
                href={viewHashes[step.view]}
                aria-current={view === step.view ? 'step' : undefined}
              >
                <span className="benchmark-number" aria-hidden="true">
                  {index + 1}
                </span>
                {step.label}
              </a>
            </li>
          ))}
        </ol>
      </div>
    </nav>
  )
}

function OverviewRun({
  item,
  latest,
  onOpen,
  place,
}: {
  item: SavedRun
  latest: boolean
  place: string | null
  onOpen: (item: SavedRun) => void
}) {
  const { run, error, retry } = useEvaluateRun(item.runId)
  const result = run?.report?.results[0]
  const rate = result?.pass_rate?.mean
  const latency = result?.latency_s?.p50
  const cost = result?.cost_per_100_conversations_usd
  // A metric is only "Not measured" once a finished run has loaded without it.
  const missing = run
    ? isFinal(run.state)
      ? 'Not measured'
      : 'Pending'
    : error
      ? 'Not loaded'
      : 'Loading…'
  return (
    <tr>
      <th scope="row">
        <button
          className="inline-link"
          title={item.agent}
          onClick={() => onOpen(item)}
        >
          {agentDisplayName(
            place
              ? (item.label || item.agent).replace(/@\d+$/, '')
              : item.label || item.agent,
          )}
        </button>
        <small>
          {[place, latest ? 'Latest for this agent' : '']
            .filter(Boolean)
            .join(' · ')}
        </small>
      </th>
      <td>
        <span className="benchmark-origin">Lab run</span>
        <small>{stateWords[run?.state ?? item.state]}</small>
      </td>
      <td>
        {rate == null ? missing : formatPercent(rate)}
        <small>
          {result
            ? `${result.case_count} ${result.case_count === 1 ? 'case' : 'cases'} · ${repeatCount(result.repeats)}`
            : 'Checked pass rate'}
        </small>
      </td>
      <td>
        {latency == null ? missing : `${latency.toFixed(2)} s`}
        <small>P50 reply time</small>
      </td>
      <td>
        {cost == null ? missing : usdApprox(cost / 100)}
        <small>Est. cost / task</small>
      </td>
      <td>
        {error ? (
          <>
            <span role="alert">{error}</span>
            <button className="inline-link" onClick={retry}>
              Retry
            </button>
          </>
        ) : !run ? (
          <span role="status">Loading metrics…</span>
        ) : (
          <button className="eval-secondary" onClick={() => onOpen(item)}>
            Open result
          </button>
        )}
      </td>
    </tr>
  )
}

// The first thing on the Overview once a run has finished: what it measured and where to look next.
function LatestResult({
  item,
  change,
  onOpen,
}: {
  item: SavedRun
  change: ReturnType<typeof passRateChange>
  onOpen: (item: SavedRun) => void
}) {
  const headingId = useId()
  const { run, error, retry } = useEvaluateRun(item.runId)
  const result = run?.report?.results[0]
  const rate = result?.pass_rate?.mean
  const latency = result?.latency_s?.p50
  const cost = result?.cost_per_100_conversations_usd
  const missing = run ? 'Not measured' : error ? 'Not loaded' : 'Loading…'
  const name = agentDisplayName(item.label || item.agent)
  return (
    <section className="benchmark-latest" aria-labelledby={headingId}>
      <div className="benchmark-latest-heading">
        <h2 id={headingId}>Latest result · {name}</h2>
        {item.finishedAt && (
          <p>
            Finished{' '}
            <time dateTime={item.finishedAt}>{dateLabel(item.finishedAt)}</time>
          </p>
        )}
      </div>
      <p className="benchmark-latest-verdict">
        {item.headline || 'Finished. Open the result to read what was checked.'}
      </p>
      <dl className="benchmark-latest-metrics">
        <div>
          <dt>Checked pass rate</dt>
          <Metric
            value={rate == null ? null : formatPercent(rate)}
            missing={missing}
          />
          {change && rate != null && (
            <dd className="benchmark-latest-change">
              {changeLabel(change.points)} the previous matching run (
              {runDate(change.previous)}). Each run used {change.caseCount}{' '}
              {change.caseCount === 1 ? 'case' : 'cases'} ×{' '}
              {repeatCount(change.repeats)}. Observed change, not a verdict.
            </dd>
          )}
        </div>
        <div>
          <dt>Typical reply (P50)</dt>
          <Metric
            value={latency == null ? null : `${latency.toFixed(2)} s`}
            missing={missing}
          />
        </div>
        <div>
          <dt>Est. cost per task</dt>
          <Metric
            value={cost == null ? null : usdApprox(cost / 100)}
            missing={missing}
          />
        </div>
      </dl>
      {error && (
        <p role="alert">
          {error}{' '}
          <button className="inline-link" onClick={retry}>
            Retry
          </button>
        </p>
      )}
      <p className="benchmark-latest-note">
        Measured on this test set only. It isn’t a production-readiness verdict.
      </p>
      <div className="benchmark-latest-actions">
        <button className="eval-primary" onClick={() => onOpen(item)}>
          See why: open the evidence
        </button>
      </div>
    </section>
  )
}

// A missing number reads as a quiet status, never as a measured value.
const Metric = ({
  value,
  missing,
}: {
  value: string | null
  missing: string
}) =>
  value === null ? (
    <dd className="benchmark-latest-missing">{missing}</dd>
  ) : (
    <dd>{value}</dd>
  )

const runDate = (run: CompareRun) =>
  run.createdAt ? dateLabel(run.createdAt) : 'date not recorded'

function changeLabel(points: number): string {
  if (points === 0) return 'Same as'
  const size = Math.abs(points)
  const rounded = Number(size.toFixed(1))
  const direction = points > 0 ? 'Up' : 'Down'
  return size < 0.1
    ? `${direction} less than 0.1 percentage points from`
    : `${direction} ${rounded} percentage ${rounded === 1 ? 'point' : 'points'} from`
}

export function BenchmarkOverview({
  draft,
  foundryPortal,
  onLabAgents,
  onOpenRun,
  onSetup,
  onRecorded,
}: {
  draft: { agent: string; version: string }
  foundryPortal?: string | null
  onLabAgents: () => void
  onOpenRun: (item: SavedRun) => void
  onSetup: StartTest
  onRecorded: () => void
}) {
  const [savedKey, setSavedKey] = useState(0)
  const saved = useSavedRuns(true, String(savedKey))
  // Follow a run that is still going, and read the saved list again once it ends.
  const going = saved.value?.find(
    (item) => item.state === 'queued' || item.state === 'running',
  )
  const followed = useEvaluateRun(going?.runId ?? null)
  const [refreshedFor, setRefreshedFor] = useState('')
  const ended =
    going && followed.run && isFinal(followed.run.state) ? going.runId : ''
  if (ended && refreshedFor !== ended) {
    setRefreshedFor(ended)
    setSavedKey((value) => value + 1)
  }
  const status = useEvaluateStatus(true)
  const foundryAgents = useFoundryAgents(true)
  const comparable = useCompareRuns(
    savedKey,
    saved.value?.some((run) => run.state === 'done'),
  )
  const groups = testSetGroups(comparable.runs ?? [])
  function compareLatest(runId: string) {
    const finished = groups
      .find((group) => group.runs.some((run) => run.id === runId))
      ?.runs.filter((run) => run.completion === 'complete')
    if (!finished?.some((run) => run.id === runId)) return
    const peer = finished.find((run) => run.id !== runId)
    if (!peer) return
    return {
      href: compareLink([peer.id, runId], peer.id, {
        ...firstView,
        compared: runId,
      }).hash,
      baseline: peer.label,
    }
  }
  const ordered = [...(saved.value ?? [])].sort((a, b) =>
    (b.finishedAt ?? '').localeCompare(a.finishedAt ?? ''),
  )
  const runs = ordered
    .filter(
      (item, index) =>
        !ordered
          .slice(0, index)
          .some((earlier) => earlier.agent === item.agent),
    )
    .slice(0, 6)
  const place = placeTags(runs.map((item) => item.agent))
  const latest = latestFinished(saved.value)
  return (
    <main className="secondary-view benchmark-page">
      <div className="benchmark-width">
        <header className="benchmark-intro">
          <h1>Benchmarks</h1>
          <button type="button" className="inline-link" onClick={onRecorded}>
            Browse recorded scorecards
          </button>
        </header>
        {latest && (
          <LatestResult
            key={latest.runId}
            item={latest}
            change={passRateChange(comparable.runs ?? [], latest.runId)}
            onOpen={onOpenRun}
          />
        )}
        <section className="benchmark-levels" aria-label="Start a test">
          <dl>
            <div>
              <dt>Compare agents or versions</dt>
              <dd>
                Repeat the same Standard checks or saved suite on each target.
              </dd>
              <dd>
                <button
                  className="eval-primary"
                  onClick={() => onSetup('benchmark')}
                >
                  Set up a Benchmark
                </button>
              </dd>
            </div>
            <div>
              <dt>Spot-check one agent</dt>
              <dd>Try a few questions. This result won’t appear in Compare.</dd>
              <dd>
                <button
                  className="eval-secondary"
                  onClick={() => onSetup('quick')}
                >
                  Start a Quick Check
                </button>
              </dd>
            </div>
          </dl>
        </section>
        <FirstRunGuide
          status={status}
          agents={foundryAgents}
          runs={saved}
          draft={draft}
          foundryPortal={foundryPortal}
          onLabAgents={onLabAgents}
          onOpenRun={onOpenRun}
          onSetup={onSetup}
          compareLatest={compareLatest}
          comparisonError={comparable.error}
          onRetryComparison={comparable.retry}
        />
        <section
          className="benchmark-recent"
          aria-labelledby="benchmark-recent"
        >
          <div className="benchmark-section-heading">
            <h2 id="benchmark-recent">Recent runs</h2>
            <a href={viewHashes.compare}>Track regressions in Compare</a>
            <a href={viewHashes.trends}>View all in Trends</a>
          </div>
          <p>
            Saved in this Lab. Pass rate describes the configured checks, not
            semantic correctness. Missing metrics are not zero.
          </p>
          {saved.error ? (
            <div role="alert">
              <p>{saved.error}</p>
              <button className="eval-secondary" onClick={saved.retry}>
                Reload runs
              </button>
            </div>
          ) : !saved.value ? (
            <p role="status">Loading recent runs…</p>
          ) : !runs.length ? (
            <div className="benchmark-empty">
              <h3>No runs in this Lab yet</h3>
              <p>
                Your first result appears here once a run finishes. Browsing
                recorded scorecards doesn’t create a run.
              </p>
            </div>
          ) : (
            <table className="benchmark-runs" aria-label="Recent Lab runs">
              <thead>
                <tr>
                  <th scope="col">Agent / version</th>
                  <th scope="col">Origin / status</th>
                  <th scope="col">Checked pass rate</th>
                  <th scope="col">Latency</th>
                  <th scope="col">Cost</th>
                  <th scope="col">Next action</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((item, index) => (
                  <OverviewRun
                    key={item.runId}
                    item={item}
                    latest={
                      !runs
                        .slice(0, index)
                        .some((earlier) => earlier.agent === item.agent)
                    }
                    onOpen={onOpenRun}
                    place={place(item.agent)}
                  />
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>
    </main>
  )
}

const guidance = {
  evaluate: {
    text: 'Run a small set of checks against one target. Review the cases and estimated cost before starting.',
    next: 'experiments',
    action: 'Browse recorded scorecards',
  },
  experiments: {
    text: 'Read recorded scorecards and case evidence. These results come from earlier runs, not a new check.',
    next: 'trends',
    action: 'Open Trends',
  },
  trends: {
    text: 'Review saved run history and open individual runs to see the evidence behind the trend.',
    next: 'evaluate',
    action: 'Open Quick Check',
  },
  performance: {
    text: 'Review reply times in this browser session and reference prices; they aren’t benchmark results.',
    next: 'chat',
    action: 'Open Chat',
  },
} as const

export function BenchmarkGuidance({
  view,
  labRun = false,
}: {
  view: keyof typeof guidance
  labRun?: boolean
}) {
  const content =
    view === 'evaluate' && labRun
      ? {
          text: 'Follow the run you started, then review its actual case evidence.',
          next: 'experiments' as const,
          action: 'Open Results',
        }
      : view === 'experiments' && labRun
        ? {
            text: 'These results are from the run you started. Use case evidence to decide what to change, then retest the same pinned target.',
            next: 'configure' as const,
            action: 'Review configuration',
          }
        : guidance[view]
  return (
    <div className="benchmark-guidance">
      <div className="benchmark-width">
        <p>{content.text}</p>
        <div className="benchmark-guidance-links">
          {view === 'experiments' && (
            <a href={viewHashes.improve}>Improve from these results</a>
          )}
          <a href={viewHashes[content.next]}>{content.action}</a>
        </div>
      </div>
    </div>
  )
}
