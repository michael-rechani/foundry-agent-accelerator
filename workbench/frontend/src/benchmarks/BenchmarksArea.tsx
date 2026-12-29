import { ArrowRight } from 'lucide-react'
import { useState } from 'react'
import { viewHashes, type View } from '../navigation'
import {
  useEvaluateRun,
  useEvaluateStatus,
  useFoundryAgents,
  useSavedRuns,
} from '../evaluate-client'
import { isFinal, stateWords, usdApprox, type SavedRun } from '../evaluate'
import { formatPercent } from '../format-percent.ts'
import { FirstRunGuide } from './FirstRunGuide'
import './benchmarks.css'

const steps = [
  { view: 'connect', label: 'Connect' },
  { view: 'configure', label: 'Configure' },
  { view: 'evaluate', label: 'Run' },
  { view: 'experiments', label: 'Analyze' },
  { view: 'compare', label: 'Compare' },
  { view: 'improve', label: 'Improve' },
] as const

const resources = [
  { view: 'benchmarks', label: 'Overview' },
  { view: 'trends', label: 'Trends' },
  { view: 'performance', label: 'Performance & pricing' },
] as const

export function BenchmarkNavigation({ view }: { view: View }) {
  return (
    <nav className="benchmark-nav" aria-label="Benchmarks">
      <div className="benchmark-width">
        <div className="benchmark-resources">
          {resources.map((item) => (
            <a
              key={item.view}
              href={viewHashes[item.view]}
              aria-current={view === item.view ? 'page' : undefined}
            >
              {item.label}
            </a>
          ))}
        </div>
        <ol className="benchmark-steps" aria-label="Benchmark workflow">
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

function Action({ to, children }: { to: View; children: string }) {
  return (
    <a className="benchmark-action" href={viewHashes[to]}>
      {children} <ArrowRight size={17} aria-hidden="true" />
    </a>
  )
}

function OverviewRun({
  item,
  latest,
  onOpen,
}: {
  item: SavedRun
  latest: boolean
  onOpen: (item: SavedRun) => void
}) {
  const { run, error, retry } = useEvaluateRun(item.runId)
  const result = run?.report?.results[0]
  const rate = result?.pass_rate?.mean
  const latency = result?.latency_s?.p50
  const cost = result?.cost_per_100_conversations_usd
  return (
    <tr>
      <th scope="row">
        <button className="inline-link" onClick={() => onOpen(item)}>
          {item.label || item.agent}
        </button>
        <small>
          {item.agent}
          {latest ? ' · Latest for this agent' : ''}
        </small>
      </th>
      <td>
        <span className="benchmark-origin">Lab run</span>
        <small>{stateWords[run?.state ?? item.state]}</small>
      </td>
      <td>
        {rate == null ? 'Not measured' : formatPercent(rate)}
        <small>
          {result
            ? `${result.case_count} cases · ${result.repeats} repeats`
            : 'Checked pass rate'}
        </small>
      </td>
      <td>
        {latency == null ? 'Not measured' : `${latency.toFixed(2)} s`}
        <small>P50 reply time</small>
      </td>
      <td>
        {cost == null ? 'Not measured' : usdApprox(cost / 100)}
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

export function BenchmarkOverview({
  draft,
  foundryPortal,
  onLabAgents,
  onOpenRun,
  onConfigureRun,
  onRecorded,
}: {
  draft: { agent: string; version: string }
  foundryPortal?: string | null
  onLabAgents: () => void
  onOpenRun: (item: SavedRun) => void
  onConfigureRun: (item: SavedRun) => void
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
  return (
    <main className="secondary-view benchmark-page">
      <div className="benchmark-width">
        <div className="benchmark-intro">
          <div>
            <h1>Benchmarks</h1>
            <p>
              Test how an agent handles a task, then use the results to decide
              what to change.
            </p>
            <Action to="connect">Start a Quick Check</Action>
          </div>
          <aside
            className="benchmark-aside"
            aria-labelledby="benchmark-evidence"
          >
            <h2 id="benchmark-evidence">Know what you’re measuring</h2>
            <p>
              A Quick Check tests one target. A recorded scorecard is evidence
              from an earlier run, not a result from your agent.
            </p>
            <button className="inline-link" onClick={onRecorded}>
              Browse recorded scorecards
            </button>
          </aside>
        </div>
        <FirstRunGuide
          status={status}
          agents={foundryAgents}
          runs={saved}
          draft={draft}
          foundryPortal={foundryPortal}
          onLabAgents={onLabAgents}
          onOpenRun={onOpenRun}
          onConfigureRun={onConfigureRun}
        />
        <section
          className="benchmark-recent"
          aria-labelledby="benchmark-recent"
        >
          <div className="benchmark-section-heading">
            <h2 id="benchmark-recent">Recent runs</h2>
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
                  />
                ))}
              </tbody>
            </table>
          )}
        </section>
        <section
          className="benchmark-levels"
          aria-labelledby="benchmark-levels"
        >
          <h2 id="benchmark-levels">Choose the depth of your test</h2>
          <dl>
            <div>
              <dt>Quick Check</dt>
              <dd>
                Try a few questions against a supported agent. Use it to spot
                issues, not to draw a release conclusion.
              </dd>
              <dd className="benchmark-level-status">Open from Run</dd>
            </div>
            <div>
              <dt>Benchmark</dt>
              <dd>
                Reuse the same test suite and conditions to compare targets.
              </dd>
              <dd className="benchmark-level-status">Coming next</dd>
            </div>
            <div>
              <dt>Regression</dt>
              <dd>
                Rerun a baseline suite across versions to catch changes over
                time.
              </dd>
              <dd className="benchmark-level-status">Coming next</dd>
            </div>
          </dl>
        </section>
      </div>
    </main>
  )
}

const upcoming = {
  compare: {
    title: 'Compare under the same conditions',
    why: 'A fair comparison uses the same cases and checks for every target.',
    detail:
      'Paired runs and baseline deltas are not available yet. Trends shows historical results; it is not a controlled comparison.',
    next: 'trends',
    action: 'Open Trends',
  },
} as const

type UpcomingStep = keyof typeof upcoming

export function UpcomingBenchmarkStep({ view }: { view: UpcomingStep }) {
  const step = upcoming[view]
  return (
    <main className="secondary-view benchmark-page">
      <div className="benchmark-width">
        <h1>{step.title}</h1>
        <p className="benchmark-lede">{step.why}</p>
        <section className="benchmark-upcoming" aria-labelledby="coming-next">
          <h2 id="coming-next">Coming next</h2>
          <p>{step.detail}</p>
          <Action to={step.next}>{step.action}</Action>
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
          action: 'Analyze this run',
        }
      : view === 'experiments' && labRun
        ? {
            text: 'Analyze the run you started. Use case evidence to decide what to change, then retest the same pinned target.',
            next: 'configure' as const,
            action: 'Review configuration',
          }
        : guidance[view]
  return (
    <div className="benchmark-guidance">
      <div className="benchmark-width">
        <p>{content.text}</p>
        <a href={viewHashes[content.next]}>{content.action}</a>
      </div>
    </div>
  )
}
