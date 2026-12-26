import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import {
  ArrowLeft,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  LoaderCircle,
  MessageSquare,
  Play,
  Square,
} from 'lucide-react'
import { LabRunReport } from './evaluate-report/LabRunReport'
import type { ImportedBlueprint } from './bundle-import'
import {
  EvaluateError,
  problemText,
  startRun,
  stopRun,
  useEvaluateAgents,
  useEvaluateRun,
  useEvaluateStatus,
  useSavedRuns,
  useTestSets,
} from './evaluate-client'
import {
  blockedStart,
  callsLabel,
  estimateFor,
  isFinal,
  ownQuestions,
  percentDone,
  progressSentence,
  questionsProblem,
  stateWords,
  usd,
  usdApprox,
  usdOrUnknown,
  type EvaluateAgent,
  type EvaluateRun,
  type RunState,
  type TestSet,
  spendSentence,
  spentWords,
  unknownCostNote,
} from './evaluate'

const sentenceCase = (text: string) =>
  text.charAt(0).toUpperCase() + text.slice(1)

const stateChips: Record<RunState, { icon: typeof CircleCheck; tone: string }> =
  {
    done: { icon: CircleCheck, tone: 'exp-chip-ok' },
    stopped: { icon: CircleDashed, tone: 'exp-chip-inconclusive' },
    failed: { icon: CircleAlert, tone: 'exp-chip-regression' },
    running: { icon: LoaderCircle, tone: 'eval-chip-active' },
    queued: { icon: LoaderCircle, tone: 'eval-chip-active' },
  }

function StateChip({ state }: { state: RunState }) {
  const { icon: Icon, tone } = stateChips[state]
  return (
    <span className={`exp-chip ${tone}`}>
      <Icon
        size={14}
        aria-hidden="true"
        className={isFinal(state) ? undefined : 'spin'}
      />
      {stateWords[state]}
    </span>
  )
}

const when = (value: string) => {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })
}

function Problem({
  text,
  onRetry,
  retryLabel = 'Try again',
}: {
  text: string
  onRetry?: () => void
  retryLabel?: string
}) {
  return (
    <div role="alert" className="exp-problem eval-problem">
      <p>{text}</p>
      {onRetry && (
        <button type="button" className="exp-retry" onClick={onRetry}>
          {retryLabel}
        </button>
      )}
    </div>
  )
}

function RunPanel({
  runId,
  agentLabel,
  onBack,
}: {
  runId: string
  agentLabel: (id: string) => string
  onBack: () => void
}) {
  const { run, error, retry, settle } = useEvaluateRun(runId)
  const [stopping, setStopping] = useState(false)
  const [stopError, setStopError] = useState('')
  const titleRef = useRef<HTMLHeadingElement>(null)
  const stopRef = useRef<HTMLButtonElement>(null)
  const state = run?.state

  useEffect(() => {
    titleRef.current?.focus({ preventScroll: true })
  }, [runId])
  // The Stop button leaves the page when the run ends, so keep focus on the page.
  useEffect(() => {
    if (!state || !isFinal(state)) return
    const active = document.activeElement
    if (!active || active === document.body || active === stopRef.current)
      titleRef.current?.focus({ preventScroll: true })
  }, [state])

  const stop = () => {
    setStopping(true)
    setStopError('')
    void stopRun(runId)
      .then(settle)
      .catch((problem) => {
        setStopError(problemText(problem, 'The run could not be stopped.'))
        setStopping(false)
      })
  }

  const name = run ? agentLabel(run.agent) : 'the agent'
  const live = run && !isFinal(run.state)
  return (
    <section className="eval-run" aria-labelledby="eval-run-title">
      <button type="button" className="eval-back" onClick={onBack}>
        <ArrowLeft size={14} aria-hidden="true" />
        Back to Evaluate
      </button>
      <h2 id="eval-run-title" ref={titleRef} tabIndex={-1}>
        {run && isFinal(run.state) ? `Run for ${name}` : `Evaluating ${name}`}
      </h2>
      {run && (
        <p className="eval-run-meta">
          <StateChip state={run.state} />
          {run.startedAt && <span>Started {when(run.startedAt)}</span>}
        </p>
      )}
      {error && <Problem text={error} onRetry={retry} />}
      {!run && !error && (
        <p className="exp-quiet" role="status">
          Loading the run&hellip;
        </p>
      )}
      {run && live && (
        <div className="eval-progress">
          <progress
            max={run.progress.total || 1}
            value={run.progress.done}
            aria-label="Test cases checked"
            aria-valuetext={`${percentDone(run)}% done`}
          />
          <p role="status" className="eval-progress-text">
            {progressSentence(run)}
          </p>
          <SpendBar run={run} />
          <div className="eval-actions">
            <button
              ref={stopRef}
              type="button"
              className="eval-secondary"
              disabled={stopping}
              onClick={stop}
            >
              {stopping ? (
                <LoaderCircle size={15} className="spin" aria-hidden="true" />
              ) : (
                <Square size={14} aria-hidden="true" />
              )}
              {stopping ? 'Stopping\u2026' : 'Stop'}
            </button>
            <span className="eval-hint">
              Stopping ends the run and keeps what finished.
            </span>
          </div>
          {stopError && <Problem text={stopError} />}
        </div>
      )}
      {run?.state === 'failed' && (
        <Problem
          text={
            run.error ||
            'The run did not finish. Nothing more is being spent. Start it again from Evaluate.'
          }
          onRetry={onBack}
          retryLabel="Back to Evaluate"
        />
      )}
      {run?.state === 'stopped' && (
        <p className="exp-notice eval-notice" role="status">
          {run.stopNote ? `${run.stopNote} ` : ''}
          {run.spentUsd === null
            ? 'Stopped early. What it spent is unknown.'
            : `Stopped early after spending ${spentWords(run)}.`}{' '}
          {unknownCostNote(run)}{' '}
          {run.report
            ? 'The results below cover only what finished.'
            : 'Nothing had finished, so there are no results.'}
        </p>
      )}
      {run?.report && (
        <div className="eval-report">
          <LabRunReport
            report={run.report}
            agentLabels={{ [run.agent]: name }}
          />
        </div>
      )}
    </section>
  )
}

function SpendBar({ run }: { run: EvaluateRun }) {
  if (run.spentUsd === null || run.unknownCostQuestions)
    return (
      <div className="eval-spend">
        <span className="eval-spend-label">
          {spendSentence(run)} {unknownCostNote(run)}
        </span>
      </div>
    )
  const share = run.capUsd
    ? Math.min(100, Math.round((run.spentUsd / run.capUsd) * 100))
    : 0
  return (
    <div className="eval-spend">
      <meter
        min={0}
        max={run.capUsd || 1}
        value={Math.min(run.spentUsd, run.capUsd || 1)}
        aria-label="Spent so far, out of the most this run may cost"
        aria-valuetext={`${usd(run.spentUsd)} of ${usd(run.capUsd)}`}
      />
      <span className="eval-spend-label">
        Spent {usd(run.spentUsd)} of {usd(run.capUsd)} ({share}%)
      </span>
    </div>
  )
}

function setMeta(item: TestSet): string {
  const base = item.own ? item.own.perQuestion : item.estimate
  const each = item.own ? ' each' : ''
  const size = item.own
    ? `You write up to ${item.own.max} questions`
    : `${item.caseCount} ${item.caseCount === 1 ? 'test case' : 'test cases'}`
  const money =
    base.usdLikely === null ? '' : ` \u00b7 ${usdApprox(base.usdLikely)}${each}`
  return `${size} \u00b7 about ${callsLabel(base.calls)}${each}${money}`
}

export function EvaluateAgentView({
  initialAgent = '',
  initialRunId = null,
  importedBlueprint,
  referenceReportFor,
  onOpenReference,
  onOpenChat,
}: {
  initialAgent?: string
  // Opens straight onto this run's report, for example from a point on the Trends tab.
  initialRunId?: string | null
  importedBlueprint: ImportedBlueprint | null
  // The committed report that includes this agent, if any.
  referenceReportFor: (agentId: string) => string | undefined
  onOpenReference: (reportId: string, agentId: string) => void
  onOpenChat: (agentId: string) => void
}) {
  const agentId = useId()
  const questionsId = useId()
  const questionsHintId = useId()
  const blockId = useId()
  const [pickedAgent, setPickedAgent] = useState(initialAgent)
  const [pickedSet, setPickedSet] = useState('')
  const [questionText, setQuestionText] = useState('')
  const [expectedPoints, setExpectedPoints] = useState<Map<string, string>>(
    () => new Map(),
  )
  const [runId, setRunId] = useState<string | null>(initialRunId || null)
  const [starting, setStarting] = useState(false)
  const [startError, setStartError] = useState('')
  const [savedKey, setSavedKey] = useState(0)
  const headingRef = useRef<HTMLHeadingElement>(null)

  const agents = useEvaluateAgents(true)
  const status = useEvaluateStatus(true)
  const list: EvaluateAgent[] = [
    ...(agents.value ?? []),
    ...(importedBlueprint
      ? [
          {
            id: 'imported-blueprint',
            label: `${importedBlueprint.spec.name} (instruction simulation)`,
            kind: 'imported' as const,
            testSetIds: ['custom'],
          },
        ]
      : []),
  ]
  const agent: EvaluateAgent | undefined =
    list.find((item) => item.id === pickedAgent) ?? list[0]
  const unknownRequested =
    !!initialAgent &&
    agents.value !== null &&
    !list.some((item) => item.id === initialAgent) &&
    pickedAgent === initialAgent
  const testSets = useTestSets(agent?.id ?? '')
  const sets = testSets.value ?? []
  const set = sets.find((item) => item.id === pickedSet) ?? sets[0]
  const saved = useSavedRuns(runId === null, String(savedKey))

  const own = set?.own ?? null
  const questions = own ? ownQuestions(questionText) : []
  const questionIssue = questionsProblem(questions, own)
  const estimate = set ? estimateFor(set, questions.length) : null
  const blocked = blockedStart(
    status.value,
    estimate,
    own ? questions.length : (set?.caseCount ?? 0),
  )
  const labelFor = (id: string) =>
    list.find((item) => item.id === id)?.label ?? id
  const reportId = agent ? referenceReportFor(agent.id) : undefined
  const importedIssue =
    agent?.kind === 'imported' &&
    (importedBlueprint?.spec.instructions.trim().length ?? 0) < 10
      ? 'The imported instructions need at least 10 characters for this simulation.'
      : ''
  const ready =
    !!agent &&
    !!set &&
    !!status.value &&
    !questionIssue &&
    !importedIssue &&
    !(own && !questions.length) &&
    !blocked &&
    !starting

  const back = () => {
    setRunId(null)
    setSavedKey((value) => value + 1)
    requestAnimationFrame(() => headingRef.current?.focus())
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!agent || !set || !ready) return
    setStarting(true)
    setStartError('')
    void startRun(
      agent.id,
      set.id,
      questions.map((question) => {
        const expectedPoint = expectedPoints.get(question)?.trim()
        return expectedPoint ? { question, expectedPoint } : question
      }),
      agent.kind === 'imported' && importedBlueprint
        ? {
            name: importedBlueprint.spec.name,
            instructions: importedBlueprint.spec.instructions,
          }
        : undefined,
    )
      .then(setRunId)
      .catch((problem) => {
        setStartError(
          problem instanceof EvaluateError && problem.problem
            ? problemText(problem, '')
            : problemText(problem, 'The run did not start. Nothing was run.'),
        )
      })
      .finally(() => setStarting(false))
  }

  return (
    <main className="secondary-view experiments-view eval-view">
      <div className="section-heading">
        <h1 ref={headingRef} tabIndex={-1}>
          Evaluate
        </h1>
        <p>
          Pick an agent, run a test set, and see how it does on quality, speed
          and cost.
        </p>
      </div>
      {runId ? (
        <RunPanel runId={runId} agentLabel={labelFor} onBack={back} />
      ) : (
        <>
          {status.value && !status.value.enabled && (
            <p className="exp-notice eval-availability" role="status">
              Running evaluations is not enabled in this Lab. Reference reports
              remain available in <a href="#experiments">Experiments</a>.
            </p>
          )}
          <form className="eval-form" onSubmit={submit} noValidate>
            <div className="eval-configuration">
              <section className="eval-step" aria-labelledby="eval-step-agent">
                <h2 id="eval-step-agent">
                  <span className="eval-number" aria-hidden="true">
                    1
                  </span>
                  Choose an agent
                </h2>
                {agents.error ? (
                  <Problem text={agents.error} onRetry={agents.retry} />
                ) : !agents.value ? (
                  <p className="exp-quiet" role="status">
                    Loading agents&hellip;
                  </p>
                ) : !list.length ? (
                  <p className="exp-quiet">
                    No agents can be evaluated in this Lab yet.
                  </p>
                ) : (
                  <>
                    <div className="eval-field">
                      <label htmlFor={agentId}>Agent</label>
                      <select
                        id={agentId}
                        value={agent?.id ?? ''}
                        onChange={(event) => {
                          setPickedAgent(event.target.value)
                          setPickedSet('')
                          setStartError('')
                        }}
                      >
                        {list.some((item) => item.kind === 'library') && (
                          <optgroup label="Library agents">
                            {list
                              .filter((item) => item.kind === 'library')
                              .map((item) => (
                                <option key={item.id} value={item.id}>
                                  {item.label}
                                </option>
                              ))}
                          </optgroup>
                        )}
                        {list.some((item) => item.kind === 'own') && (
                          <optgroup label="Your agents">
                            {list
                              .filter((item) => item.kind === 'own')
                              .map((item) => (
                                <option key={item.id} value={item.id}>
                                  {item.label}
                                </option>
                              ))}
                          </optgroup>
                        )}
                        {list.some((item) => item.kind === 'imported') && (
                          <optgroup label="Imported blueprint">
                            {list
                              .filter((item) => item.kind === 'imported')
                              .map((item) => (
                                <option key={item.id} value={item.id}>
                                  {item.label}
                                </option>
                              ))}
                          </optgroup>
                        )}
                      </select>
                    </div>
                    {agent?.kind === 'imported' && (
                      <p className="eval-hint">
                        This simulates the imported instructions without the
                        uploaded agent&apos;s original runtime or tools.
                        {importedIssue && ` ${importedIssue}`}
                      </p>
                    )}
                    {unknownRequested && (
                      <p className="exp-quiet" role="status">
                        That agent cannot be evaluated here yet, so the first
                        agent is shown.
                      </p>
                    )}
                    {agent && agent.kind !== 'imported' && (
                      <p className="eval-links">
                        <button
                          type="button"
                          className="inline-link"
                          onClick={() => onOpenChat(agent.id)}
                        >
                          <MessageSquare size={13} aria-hidden="true" />
                          Chat with {agent.label}
                        </button>
                        {reportId && (
                          <button
                            type="button"
                            className="inline-link"
                            onClick={() => onOpenReference(reportId, agent.id)}
                          >
                            See its reference report
                          </button>
                        )}
                      </p>
                    )}
                  </>
                )}
              </section>

              <section className="eval-step" aria-labelledby="eval-step-set">
                <h2 id="eval-step-set">
                  <span className="eval-number" aria-hidden="true">
                    2
                  </span>
                  Choose a test set
                </h2>
                {!agent ? (
                  <p className="exp-quiet">Choose an agent first.</p>
                ) : testSets.error ? (
                  <Problem text={testSets.error} onRetry={testSets.retry} />
                ) : !testSets.value ? (
                  <p className="exp-quiet" role="status">
                    Loading test sets&hellip;
                  </p>
                ) : !sets.length ? (
                  <p className="exp-quiet">
                    This agent has no test sets yet, so it cannot be evaluated
                    here.
                  </p>
                ) : (
                  <fieldset className="eval-sets">
                    <legend className="visually-hidden">Test set</legend>
                    {sets.map((item) => {
                      const checked = item.id === set?.id
                      return (
                        <label
                          key={item.id}
                          className={`eval-set${checked ? ' eval-set-on' : ''}`}
                        >
                          <input
                            type="radio"
                            name="eval-set"
                            value={item.id}
                            checked={checked}
                            onChange={() => setPickedSet(item.id)}
                          />
                          <span className="eval-set-text">
                            <strong>{item.label}</strong>
                            {item.description && (
                              <span>{item.description}</span>
                            )}
                            <span className="eval-set-meta">
                              {setMeta(item)}
                            </span>
                          </span>
                        </label>
                      )
                    })}
                  </fieldset>
                )}
              </section>

              {own && (
                <section className="eval-step" aria-labelledby="eval-step-own">
                  <h2 id="eval-step-own">
                    <span className="eval-number" aria-hidden="true">
                      3
                    </span>
                    Write your questions
                  </h2>
                  <div className="eval-field">
                    <label htmlFor={questionsId} className="visually-hidden">
                      Your own test questions
                    </label>
                    <textarea
                      id={questionsId}
                      rows={4}
                      value={questionText}
                      placeholder="One question per line"
                      aria-describedby={questionsHintId}
                      aria-invalid={questionIssue ? true : undefined}
                      onChange={(event) => setQuestionText(event.target.value)}
                    />
                    <p
                      id={questionsHintId}
                      className={`eval-hint${questionIssue ? ' eval-hint-bad' : ''}`}
                    >
                      {questionIssue ||
                        `Up to ${own.max} questions, one on each line. ${questions.length} added. Without an expected point, the Lab only checks for an answer.`}
                    </p>
                  </div>
                  {questions.slice(0, own.max).map((question, index) => (
                    <div className="eval-field" key={question}>
                      <label htmlFor={`${questionsId}-point-${index}`}>
                        Expected point for question {index + 1} (optional)
                      </label>
                      <input
                        type="text"
                        id={`${questionsId}-point-${index}`}
                        value={expectedPoints.get(question) ?? ''}
                        maxLength={own.maxCharacters}
                        onChange={(event) => {
                          const value = event.target.value
                          setExpectedPoints((points) =>
                            new Map(points).set(question, value),
                          )
                        }}
                      />
                    </div>
                  ))}
                  {questions.length > 0 && (
                    <p className="eval-hint">
                      Expected points are case-insensitive literal text
                      fragments, not checks of meaning or correctness.
                    </p>
                  )}
                </section>
              )}
            </div>

            <section
              className="eval-step eval-estimate"
              aria-labelledby="eval-step-cost"
            >
              <h2 id="eval-step-cost">
                <span className="eval-number" aria-hidden="true">
                  {own ? 4 : 3}
                </span>
                Check the cost, then start
              </h2>
              {estimate ? (
                <dl className="eval-figures">
                  <div>
                    <dt>Model calls</dt>
                    <dd>About {callsLabel(estimate.calls)}</dd>
                  </div>
                  <div>
                    <dt>Likely cost</dt>
                    <dd>
                      {estimate.usdLikely === null
                        ? 'Not available'
                        : sentenceCase(usdApprox(estimate.usdLikely))}
                    </dd>
                  </div>
                  <div>
                    <dt>Most it could cost</dt>
                    <dd>
                      {estimate.usdAtMost === null
                        ? 'Not available'
                        : usd(estimate.usdAtMost)}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="exp-quiet">
                  Pick an agent and a test set to see the cost.
                </p>
              )}
              {estimate?.usdLikely === null &&
                blocked?.problem !== 'no_list_price' && (
                  <p className="eval-hint">
                    This agent&rsquo;s model has no list price, so the Lab
                    cannot work out a cost.
                  </p>
                )}
              {status.value?.perRunCapUsd != null &&
                estimate?.usdAtMost !== null && (
                  <p className="eval-hint">
                    A run stops by itself before it spends more than{' '}
                    {usdOrUnknown(status.value.perRunCapUsd)}.
                  </p>
                )}
              {status.error ? (
                <div id={blockId}>
                  <Problem text={status.error} onRetry={status.retry} />
                </div>
              ) : !status.value ? (
                <p id={blockId} className="eval-hint" role="status">
                  Checking whether running is available&hellip;
                </p>
              ) : null}
              {blocked && (
                <p
                  id={blockId}
                  role="status"
                  className={`exp-notice eval-notice eval-block-${blocked.problem}`}
                >
                  {blocked.text}
                </p>
              )}
              <div className="eval-actions">
                <button
                  type="submit"
                  className="eval-primary"
                  disabled={!ready}
                  aria-describedby={
                    blocked || !status.value ? blockId : undefined
                  }
                >
                  {starting ? (
                    <LoaderCircle
                      size={15}
                      className="spin"
                      aria-hidden="true"
                    />
                  ) : (
                    <Play size={14} aria-hidden="true" />
                  )}
                  {starting ? 'Starting\u2026' : 'Start evaluation'}
                </button>
                <span className="eval-hint">
                  You can stop a run at any time.
                </span>
              </div>
              {startError && <Problem text={startError} />}
            </section>
          </form>

          <section className="eval-saved" aria-labelledby="eval-saved-title">
            <h2 id="eval-saved-title">Runs in this Lab</h2>
            <p className="eval-hint">
              Runs you start here are saved in this Lab. The reference reports
              under Experiments are separate and stay as they are.
            </p>
            {saved.error ? (
              <Problem text={saved.error} onRetry={saved.retry} />
            ) : !saved.value ? (
              <p className="exp-quiet" role="status">
                Loading saved runs&hellip;
              </p>
            ) : !saved.value.length ? (
              <p className="exp-quiet">
                No runs yet. Your first run will appear here.
              </p>
            ) : (
              <ul className="eval-saved-list" aria-label="Saved Lab runs">
                {saved.value.map((item) => (
                  <li key={item.runId} className="eval-saved-row">
                    <div className="eval-saved-text">
                      <strong>{item.label || labelFor(item.agent)}</strong>
                      {item.headline && <span>{item.headline}</span>}
                      <span className="eval-saved-meta">
                        <StateChip state={item.state} />
                        {item.finishedAt && (
                          <span>{when(item.finishedAt)}</span>
                        )}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="eval-secondary"
                      aria-label={`Open the run for ${item.label || labelFor(item.agent)}`}
                      onClick={() => setRunId(item.runId)}
                    >
                      Open
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </main>
  )
}
