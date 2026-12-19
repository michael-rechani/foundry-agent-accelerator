import { useSyncExternalStore } from 'react'
import { ChevronRight } from 'lucide-react'
import {
  checkKey,
  demoChecksSnapshot,
  parseChecks,
  subscribeDemoChecks,
  summarizeChecks,
  toggleDemoCheck,
} from './demo-checks'
import type { DemoScenario } from './demo-scenarios'
import './showcase.css'

export function DemoBrief({
  scenario,
  showExpected = false,
  inAnswer = false,
  recordedShown = false,
}: {
  scenario: DemoScenario
  showExpected?: boolean
  inAnswer?: boolean
  // A recorded answer from a past live run is shown below this brief.
  recordedShown?: boolean
}) {
  const detailsList = (
    <dl>
      <div>
        <dt>The situation</dt>
        <dd>{scenario.problem}</dd>
      </div>
      <div>
        <dt>What the agent does</dt>
        <dd>{scenario.agentDoes}</dd>
      </div>
      {showExpected && (
        <div className="demo-expected">
          <dt>Expected result</dt>
          <dd>
            <p>{scenario.expectedReturn}</p>
            <p className="demo-brief-note">
              {recordedShown
                ? 'What a good reply should cover. The recorded answer below is a real past answer, not a live one.'
                : 'What a good reply should cover — not a live answer yet.'}
            </p>
          </dd>
        </div>
      )}
    </dl>
  )

  return (
    <section
      className={`demo-brief${inAnswer ? ' demo-brief-in-answer' : ''}`}
      aria-label="Demo story"
    >
      {inAnswer ? (
        <details className="demo-brief-details">
          <summary>
            <ChevronRight
              className="demo-brief-chevron"
              size={14}
              aria-hidden="true"
            />
            <span>Demo context: situation &amp; what the agent checks</span>
          </summary>
          {detailsList}
        </details>
      ) : (
        <>
          {detailsList}
          <p className="demo-brief-note">{scenario.decision}</p>
        </>
      )}
    </section>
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
