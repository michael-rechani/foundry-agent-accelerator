import { ArrowRight } from 'lucide-react'
import { viewHashes, type View } from '../navigation'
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

export function BenchmarkOverview() {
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
            <Action to="evaluate">Open Quick Check</Action>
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
            <a href={viewHashes.experiments}>Browse recorded scorecards</a>
          </aside>
        </div>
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
  connect: {
    title: 'Choose an agent to test',
    why: 'Know which agent and version a result belongs to before you run a check.',
    detail:
      'Connecting additional Foundry projects or customer endpoints from this step is not available yet. Quick Check lists the targets your Lab can already use.',
    next: 'configure',
    action: 'Continue to Configure',
  },
  configure: {
    title: 'Decide what to test',
    why: 'Pick questions and checks that reflect the tasks your agent needs to handle.',
    detail:
      'Reusable test suites and dataset imports are not available here yet. You can enter cases and review run limits in Quick Check.',
    next: 'evaluate',
    action: 'Configure a Quick Check',
  },
  compare: {
    title: 'Compare under the same conditions',
    why: 'A fair comparison uses the same cases and checks for every target.',
    detail:
      'Paired runs and baseline deltas are not available yet. Trends shows historical results; it is not a controlled comparison.',
    next: 'trends',
    action: 'Open Trends',
  },
  improve: {
    title: 'Turn failures into a retest',
    why: 'Use a specific failed case to decide what to change and whether it helped.',
    detail:
      'Turning failed cases into an optimization dataset is not available here yet. Review the evidence before changing your agent or its test cases.',
    next: 'experiments',
    action: 'Review scorecards',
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

export function BenchmarkGuidance({ view }: { view: keyof typeof guidance }) {
  const content = guidance[view]
  return (
    <div className="benchmark-guidance">
      <div className="benchmark-width">
        <p>{content.text}</p>
        <a href={viewHashes[content.next]}>{content.action}</a>
      </div>
    </div>
  )
}
