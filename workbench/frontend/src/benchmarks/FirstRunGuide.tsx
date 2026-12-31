import {
  ArrowRight,
  CircleAlert,
  CircleCheck,
  LoaderCircle,
} from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { viewHashes, type View } from '../navigation'
import { useFoundryVersions } from '../evaluate-client'
import type { FoundryAgent, SavedRun } from '../evaluate'
import {
  firstRunSteps,
  latestFinished,
  stepStateWords,
  type FirstRunStep,
  type StepState,
} from './first-run'

type Read<T> = { value: T | null; error: string; retry: () => void }

function StepIcon({ state }: { state: StepState }) {
  if (state === 'done') return <CircleCheck size={20} aria-hidden="true" />
  if (state === 'attention') return <CircleAlert size={20} aria-hidden="true" />
  if (state === 'checking')
    return <LoaderCircle size={20} className="spin" aria-hidden="true" />
  return <span className="first-run-dot" aria-hidden="true" />
}

function Go({ to, children }: { to: View; children: string }) {
  return (
    <a className="benchmark-action" href={viewHashes[to]}>
      {children} <ArrowRight size={17} aria-hidden="true" />
    </a>
  )
}

export function FirstRunGuide({
  status,
  agents,
  runs,
  draft,
  foundryPortal,
  onLabAgents,
  onOpenRun,
  onConfigureRun,
  compareLatest,
  comparisonError,
  onRetryComparison,
}: {
  status: Read<{ enabled: boolean; reason: string; foundryProject: string }>
  agents: Read<FoundryAgent[]>
  runs: Read<SavedRun[]>
  draft: { agent: string; version: string }
  foundryPortal?: string | null
  onLabAgents: () => void
  onOpenRun: (item: SavedRun) => void
  // Opens Configure on the same target as a finished run.
  onConfigureRun: (item: SavedRun) => void
  compareLatest: (
    runId: string,
  ) => { href: string; baseline: string } | undefined
  comparisonError: string
  onRetryComparison: () => void
}) {
  const headingId = useId()
  const pinnedName =
    draft.agent.startsWith('foundry:') && draft.version
      ? draft.agent.slice('foundry:'.length)
      : ''
  const versions = useFoundryVersions(pinnedName)
  const pinRunnable = !pinnedName
    ? true
    : versions.error
      ? versions.error
      : versions.value
        ? versions.value.some(
            (item) => item.version === draft.version && item.runnable,
          )
        : null
  const steps = firstRunSteps({ status, agents, draft, pinRunnable, runs })
  const done = steps.filter((step) => step.state === 'done').length
  const latest = latestFinished(runs.value)
  const comparison = latest && compareLatest(latest.runId)
  const active = runs.value?.find(
    (item) => item.state === 'queued' || item.state === 'running',
  )
  const foundryChosen = draft.agent.startsWith('foundry:') && !!draft.version

  const actions = (step: FirstRunStep): ReactNode => {
    if (step.state === 'done' || step.state === 'checking') return null
    if (step.id === 'running')
      return status.error ? (
        <button className="eval-secondary" onClick={status.retry}>
          Check again
        </button>
      ) : null
    if (step.id === 'agents')
      return (
        <>
          <button className="eval-secondary" onClick={agents.retry}>
            Reload Foundry agents
          </button>
          {foundryPortal && (
            <a
              className="inline-link"
              href={foundryPortal}
              target="_blank"
              rel="noreferrer"
            >
              Open Foundry
            </a>
          )}
          <button className="inline-link" onClick={onLabAgents}>
            Test a Lab agent instead
          </button>
        </>
      )
    if (step.id === 'choose' && versions.error)
      return (
        <button className="eval-secondary" onClick={versions.retry}>
          Reload versions
        </button>
      )
    if (step.state === 'later') return null
    if (step.id === 'choose') return <Go to="connect">Choose an agent</Go>
    if (step.id === 'run') {
      // The Recent runs section below offers the retry for a failed run list.
      if (runs.error) return null
      if (active)
        return (
          <button className="eval-primary" onClick={() => onOpenRun(active)}>
            Follow the run
          </button>
        )
      return (
        <Go to={foundryChosen || draft.agent ? 'configure' : 'connect'}>
          Set up a first Quick Check
        </Go>
      )
    }
    return null
  }

  // A finished run is a first result whatever Foundry discovery says now; a Lab agent run counts too.
  if (latest)
    return (
      <section className="first-run" aria-labelledby={headingId}>
        <h2 id={headingId}>What to do next</h2>
        <p>
          Read what passed and what didn’t. Quick Checks help you spot issues;
          Compare needs Benchmarks from the same test set.
        </p>
        <ul className="first-run-after">
          <li>
            <strong>Read the evidence</strong>
            <span>
              See which questions passed, reply times and estimated cost.
            </span>
            <button className="eval-primary" onClick={() => onOpenRun(latest)}>
              Open latest result
            </button>
          </li>
          <li>
            {comparison ? (
              <>
                <strong>Compare this result</strong>
                <span>
                  Use {comparison.baseline} as the baseline. Both runs used the
                  same test set.
                </span>
                <a href={comparison.href}>Compare latest result</a>
              </>
            ) : (
              <>
                <strong>Run a comparable Benchmark</strong>
                <span>
                  Choose the same saved suite version or Standard checks for
                  each agent or version you want to compare.
                </span>
                <button
                  className="inline-link"
                  onClick={() => onConfigureRun(latest)}
                >
                  Configure another check
                </button>
                {comparisonError && (
                  <>
                    <span role="status">{comparisonError}</span>
                    <button className="inline-link" onClick={onRetryComparison}>
                      Retry matching runs
                    </button>
                  </>
                )}
              </>
            )}
          </li>
          <li>
            <strong>Compare over time</strong>
            <span>See how saved runs change across versions.</span>
            <a href={viewHashes.trends}>Open Trends</a>
          </li>
          <li>
            <strong>Share a result</strong>
            <span>
              Open a result, then export it as JSON, HTML or a printable
              scorecard.
            </span>
            <button className="inline-link" onClick={() => onOpenRun(latest)}>
              Open result to export
            </button>
          </li>
        </ul>
      </section>
    )

  return (
    <section className="first-run" aria-labelledby={headingId}>
      <div className="first-run-heading">
        <h2 id={headingId}>Get started</h2>
        <p className="first-run-count">
          {done} of {steps.length} done
        </p>
      </div>
      <p>
        Each step shows what the Lab can see right now. Nothing here starts a
        run or spends anything.
      </p>
      <ol className="first-run-steps">
        {steps.map((step) => {
          const extra = actions(step)
          return (
            <li
              key={step.id}
              className={`first-run-step first-run-${step.state}`}
              aria-current={step.state === 'next' ? 'step' : undefined}
            >
              <span className="first-run-icon">
                <StepIcon state={step.state} />
              </span>
              <div className="first-run-body">
                <h3>
                  {step.title}
                  <span className="visually-hidden">: </span>
                  <span className="first-run-state">
                    {stepStateWords[step.state]}
                  </span>
                </h3>
                <p role={step.state === 'checking' ? 'status' : undefined}>
                  {step.detail}
                </p>
                {extra && <div className="first-run-actions">{extra}</div>}
              </div>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
