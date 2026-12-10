import { useState, useSyncExternalStore } from 'react'
import {
  ArrowRight,
  Check,
  Clipboard,
  FlaskConical,
  Landmark,
  LifeBuoy,
  ScanText,
  ShoppingCart,
  type LucideIcon,
} from 'lucide-react'
import { DemoBrief } from './DemoBrief'
import {
  demoScenarios,
  agentForDemo,
  type DemoScenario,
} from './demo-scenarios'
import {
  checkKey,
  demoChecksSnapshot,
  parseChecks,
  subscribeDemoChecks,
  summarizeChecks,
  toggleDemoCheck,
} from './demo-checks'
import type { CreatedAgent } from './agent-creation-client'
import { isPreviewId } from './library-catalog'
import type { Agent, Config } from './workspace-config'
import './showcase.css'

const scenarioIcons: Record<string, LucideIcon> = {
  'support-escalation': LifeBuoy,
  'finance-control': Landmark,
  'form-extraction': ScanText,
  'purchasing-orders': ShoppingCart,
}

export function ExploreDemos({
  config,
  agents,
  created,
  previewFor,
  loadingAgents,
  agentError,
  busy,
  onLoad,
  onCreate,
  onChat,
  onBack,
}: {
  config: Config
  agents: Agent[]
  created: CreatedAgent[]
  previewFor: (templateId: string) => Agent | undefined
  loadingAgents: boolean
  agentError: string
  busy: boolean
  onLoad: (scenario: DemoScenario) => void
  onCreate: (label?: string) => void
  onChat: () => void
  onBack: () => void
}) {
  const [selected, setSelected] = useState(demoScenarios[0])
  const [copyStatus, setCopyStatus] = useState('')
  const agent = agentForDemo(selected, agents, created, previewFor)
  const preview = !!agent && isPreviewId(agent.id)

  async function copyInput() {
    try {
      await navigator.clipboard.writeText(selected.input)
      setCopyStatus('Example input copied.')
    } catch {
      setCopyStatus(
        'Clipboard unavailable. Open Example input and select the text to copy it.',
      )
    }
  }

  return (
    <main className="demo-explorer" aria-label="Guided demos">
      <div className="demo-introduction">
        <button className="inline-link" onClick={onBack}>
          Back to the library
        </button>
        <h1>From paperwork to a clear next step.</h1>
        <p>
          Pick a practical question. Explore the evidence. Then try an agent and
          check what it actually returns.{' '}
          <a
            href="https://github.com/michael-rechani/foundry-agent-accelerator/blob/main/docs/demo-script.md"
            target="_blank"
            rel="noreferrer"
          >
            Read the presenter demo script
          </a>
          .
        </p>
        <button className="inline-link" onClick={onChat}>
          Go straight to Chat <ArrowRight size={16} />
        </button>
      </div>
      <div className="demo-layout">
        <nav className="demo-choices" aria-label="Demo scenarios">
          {demoScenarios.map((scenario) => {
            const Icon = scenarioIcons[scenario.id] ?? LifeBuoy
            return (
              <button
                key={scenario.id}
                aria-pressed={selected.id === scenario.id}
                onClick={() => {
                  setSelected(scenario)
                  setCopyStatus('')
                }}
              >
                <Icon size={23} aria-hidden="true" />
                <span>
                  <strong>{scenario.task}</strong>
                  <span>{scenario.title}</span>
                </span>
                <ArrowRight size={17} aria-hidden="true" />
              </button>
            )
          })}
        </nav>
        <article className="demo-story" aria-labelledby="demo-story-title">
          <header>
            <h2 id="demo-story-title">{selected.title}</h2>
            <p>{selected.description}</p>
          </header>
          <DemoBrief scenario={selected} showExpected />
          <div className="demo-actions">
            {agent ? (
              <button
                className="demo-primary"
                disabled={busy}
                onClick={() => onLoad(selected)}
              >
                Load example <ArrowRight size={17} />
              </button>
            ) : config.agent_creation ? (
              <button
                className="demo-primary"
                disabled={busy}
                onClick={() => onCreate(selected.templateLabel)}
              >
                Choose {selected.templateLabel} <ArrowRight size={17} />
              </button>
            ) : (
              <p>
                No matching agent is configured. Ask the Lab operator to enable
                one.
              </p>
            )}
            <button className="demo-copy" onClick={() => void copyInput()}>
              <Clipboard size={16} /> Copy input
            </button>
          </div>
          <p className="demo-execution-note">
            {agent
              ? `Uses ${preview ? `the ${agent.label} library preview` : agent.label}. Loading only fills the composer; you choose when to Send.`
              : 'This story is available to read now. Using its template requires preparing and publishing an agent; nothing is created automatically.'}{' '}
            {config.mode === 'preview'
              ? 'Local preview makes no model calls and saves no chats.'
              : preview
                ? 'Sending calls the model and uses tokens. Preview chats are not saved.'
                : config.history_enabled
                  ? config.history_scope === 'owner'
                    ? 'Sending invokes Foundry and uses model tokens. Saved chats are private to your account.'
                    : 'Sending invokes Foundry and uses model tokens. Saved chats are shared in this Lab.'
                  : 'Sending invokes Foundry and uses model tokens. Chats stay private to your account.'}
          </p>
          <p className="demo-example-label">
            <FlaskConical size={16} aria-hidden="true" />
            Example walkthrough, not a live model result
          </p>
          <div className="demo-evidence">
            <h3>What to look for</h3>
            <ol>
              {selected.findings.map((finding) => (
                <li key={finding.source}>
                  <Check size={17} aria-hidden="true" />
                  <div>
                    <strong>{finding.label}</strong>
                    <p>{finding.detail}</p>
                    <span className="demo-source">{finding.source}</span>
                  </div>
                </li>
              ))}
            </ol>
          </div>
          <details className="demo-input" key={selected.id}>
            <summary>Example input</summary>
            <pre>{selected.input}</pre>
          </details>
          <details className="demo-test-path" key={`${selected.id}-steps`}>
            <summary>Test path: {selected.steps.length} steps</summary>
            <p>Example checks, not a live model result.</p>
            <ol>
              {selected.steps.map((step) => (
                <li key={step.title}>
                  <strong>{step.title}</strong>
                  <ul>
                    {step.expect.map((expectation) => (
                      <li key={expectation}>{expectation}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ol>
          </details>
          {loadingAgents && (
            <p role="status">Checking which agents are available...</p>
          )}
          {agentError && (
            <p className="demo-error" role="alert">
              {agentError}
            </p>
          )}
          {copyStatus && <p role="status">{copyStatus}</p>}
        </article>
      </div>
      <div className="demo-next">
        <div>
          <h2>Want a version of your own?</h2>
          <p>
            Try any agent in the library first. Then make your own copy and
            change its instructions. Publishing a copy needs operator approval.
          </p>
        </div>
        {config.agent_creation && (
          <button className="inline-link" onClick={() => onCreate()}>
            Make your own agent <ArrowRight size={17} />
          </button>
        )}
      </div>
    </main>
  )
}

export function DemoRunGuide({
  scenario,
  presenting,
  busy,
  onFresh,
  onClose,
  onLoadStep,
}: {
  scenario: DemoScenario
  presenting: boolean
  busy: boolean
  onFresh: () => void
  onClose: () => void
  onLoadStep: (prompt: string) => void
}) {
  const raw = useSyncExternalStore(subscribeDemoChecks, () =>
    demoChecksSnapshot(scenario.id),
  )
  const marks = parseChecks(raw)
  return (
    <details className="demo-run-guide" open={presenting}>
      <summary>Demo guide: {scenario.task}</summary>
      <p>
        Expected findings, not a live result. Load each step, choose when to
        send it, then tick each check that the actual reply meets. Marks stay in
        this browser tab only.
      </p>
      <ol className="demo-steps">
        {scenario.steps.map((step, stepIndex) => (
          <li key={step.title}>
            <div className="demo-step-head">
              <strong>
                Step {stepIndex + 1}: {step.title}
              </strong>
              <button
                className="inline-link"
                disabled={busy}
                aria-label={`Load step ${stepIndex + 1}: ${step.title}`}
                onClick={() => onLoadStep(step.prompt)}
              >
                Load this prompt
              </button>
            </div>
            <ul>
              {step.expect.map((expectation, itemIndex) => {
                const key = checkKey(stepIndex, itemIndex)
                return (
                  <li key={key}>
                    <label>
                      <input
                        type="checkbox"
                        checked={marks.has(key)}
                        onChange={() => toggleDemoCheck(scenario.id, key)}
                      />
                      <span>{expectation}</span>
                    </label>
                  </li>
                )
              })}
            </ul>
          </li>
        ))}
      </ol>
      <p className="demo-check-summary" role="status">
        {summarizeChecks(scenario, marks)}
      </p>
      <p>{scenario.decision}</p>
      <div className="demo-guide-actions">
        <button className="inline-link" disabled={busy} onClick={onFresh}>
          Start fresh with this example
        </button>
        <button className="inline-link" onClick={onClose}>
          Close guide
        </button>
      </div>
      <p>
        Starting fresh only clears local messages after confirmation. It never
        deletes shared history or stops a deployed agent.
      </p>
    </details>
  )
}
