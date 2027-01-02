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
import { AddToChat, type ChatLinkActions } from './AddToChat'
import { EndpointReadiness, FoundryReadiness } from './EvaluateCapabilities'
import type { ImportedBlueprint } from './bundle-import'
import { crumbs } from './navigation'
import type { BenchmarkDraft } from './benchmarks/benchmark-draft'
import {
  ComparisonProgress,
  type ComparisonOpen,
} from './benchmarks/ComparisonProgress'
import type { SubmittedQuestion } from './benchmarks/benchmark-evidence'
import { RunProgress } from './benchmarks/RunProgress'
import { SuitePanel } from './benchmarks/SuitePanel'
import { LiteralCheckPreview } from './benchmarks/LiteralCheckPreview'
import {
  literalCheckHelp,
  literalCheckLabel,
  normalizeTypedCheckPhrase,
} from './benchmarks/literal-check'
import { DraftPanel } from './benchmarks/DraftPanel'
import type { SuiteChoice } from './benchmarks/suites'
import { starterQuestions } from './benchmarks/first-run'
import { RunSummary } from './benchmarks/RunSummary'
import { RunPlan } from './benchmarks/RunPlan'
import { benchmarkAdvice, planUsd } from './benchmarks/run-plan'
import {
  EvaluateError,
  problemText,
  startRun,
  stopRun,
  useCustomerEndpoints,
  useEvaluateAgents,
  useEvaluateRun,
  useEvaluateStatus,
  useFoundryAgents,
  useFoundryVersions,
  useSavedRuns,
  useTestSets,
  fetchTestSets,
  startComparison,
} from './evaluate-client'
import {
  blockedStart,
  callsLabel,
  estimateFor,
  MAX_REPEATS,
  MAX_COMPARISON_TARGETS,
  sumEstimates,
  countLabel,
  benchmarkFloor,
  foundryTarget,
  isEndpoint,
  isFinal,
  ownQuestions,
  qualityOverBudget,
  questionsProblem,
  repeatCount,
  stateWords,
  usdAtMost,
  usdApprox,
  usdOrUnknown,
  type EvaluateAgent,
  type EvaluateRun,
  type RunState,
  type TestSet,
  stoppedNotice,
} from './evaluate'
import { qualityUsdAtMost } from './quality-scores'
import { agentDisplayName, placeTags, suiteDisplayName } from './agent-names'

const sentenceCase = (text: string) =>
  text.charAt(0).toUpperCase() + text.slice(1)

const stateChips: Record<RunState, { icon: typeof CircleCheck; tone: string }> =
  {
    done: { icon: CircleCheck, tone: 'exp-chip-ok' },
    stopped: { icon: CircleDashed, tone: 'exp-chip-inconclusive' },
    interrupted: { icon: CircleAlert, tone: 'exp-chip-inconclusive' },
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

export function RunPanel({
  runId,
  agentLabel,
  onBack,
  backLabel = 'Back to Run',
  onEvidence,
  chatLink,
}: {
  runId: string
  agentLabel: (id: string) => string
  onBack: () => void
  backLabel?: string
  onEvidence?: (run: EvaluateRun) => void
  chatLink?: ChatLinkActions
}) {
  const { run, error, retry, settle } = useEvaluateRun(runId)
  const [stopping, setStopping] = useState(false)
  const [stopError, setStopError] = useState('')
  const titleRef = useRef<HTMLHeadingElement>(null)
  const stopRef = useRef<HTMLButtonElement>(null)
  const state = run?.state

  useEffect(() => {
    if (run?.report && isFinal(run.state)) onEvidence?.(run)
  }, [run, onEvidence])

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

  const name = agentDisplayName(
    run ? run.label || agentLabel(run.agent) : 'the agent',
  )
  const foundry = run?.agent.startsWith('foundry:')
  const live = run && !isFinal(run.state)
  return (
    <section className="eval-run" aria-labelledby="eval-run-title">
      <button type="button" className="eval-back" onClick={onBack}>
        <ArrowLeft size={14} aria-hidden="true" />
        {backLabel}
      </button>
      <h2 id="eval-run-title" ref={titleRef} tabIndex={-1}>
        {run?.benchmark
          ? `Benchmark for ${name}`
          : foundry
            ? `Quick Check for ${name}`
            : run && isFinal(run.state)
              ? `Run for ${name}`
              : `Evaluating ${name}`}
      </h2>
      {run && (
        <p className="eval-run-meta">
          <StateChip state={run.state} />
          {run.testSetLabel && (
            <span>{suiteDisplayName(run.testSetLabel)}</span>
          )}
          {run.benchmark && <span>Benchmark · {repeatCount(run.repeats)}</span>}
          {run.startedAt && <span>Started {when(run.startedAt)}</span>}
        </p>
      )}
      {error && <Problem text={error} onRetry={retry} />}
      {!run && !error && (
        <p className="exp-quiet" role="status">
          Loading the run&hellip;
        </p>
      )}
      {live && foundry && !run.benchmark && (
        <p className="eval-hint">
          The pinned Foundry version is answering live. The scorecard will show
          which basic checks passed, not whether answers were correct.
        </p>
      )}
      {live && stopError && <Problem text={stopError} />}
      {run?.state === 'failed' && (
        <Problem
          text={
            run.error ||
            'The run did not finish. Nothing more is being spent. Start again from Run.'
          }
          onRetry={onBack}
          retryLabel={backLabel}
        />
      )}
      {run?.state === 'stopped' && (
        <p className="exp-notice eval-notice" role="status">
          {stoppedNotice(run)}
        </p>
      )}
      {run?.state === 'interrupted' && (
        <p className="exp-notice eval-notice" role="status">
          Partial results. {run.stopNote || 'This run did not finish.'}
        </p>
      )}
      {run?.quality?.state === 'scoring' && (
        <p className="eval-quality-status" role="status">
          <LoaderCircle size={14} className="spin" aria-hidden="true" />
          Scoring answers with Foundry evaluators&hellip;
        </p>
      )}
      {chatLink &&
        run?.chatCandidate &&
        run.state === 'done' &&
        !run.benchmark &&
        !run.error &&
        run.report?.mode === 'live' && (
          <AddToChat
            key={run.runId}
            runId={run.runId}
            candidate={run.chatCandidate}
            actions={chatLink}
          />
        )}
      {run?.report && (
        <div className="eval-report">
          <LabRunReport
            report={run.report}
            agentLabels={{ [run.agent]: name }}
            keptTextRunId={run.keepText ? run.runId : undefined}
            quality={run.quality}
          />
        </div>
      )}
      {run && (live || run.cases) && (
        <RunProgress run={run}>
          {live && (
            <button
              ref={stopRef}
              type="button"
              className="eval-secondary"
              disabled={stopping}
              onClick={stop}
              title="Stopping ends the run and keeps completed cases."
            >
              {stopping ? (
                <LoaderCircle size={15} className="spin" aria-hidden="true" />
              ) : (
                <Square size={14} aria-hidden="true" />
              )}
              {stopping ? 'Stopping\u2026' : 'Stop'}
            </button>
          )}
        </RunProgress>
      )}
    </section>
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
  chatLink,
  draft,
  onDraftChange,
  stage,
  onContinue,
  onRunOpened,
  onRunEvidence,
  onSavedRunOpened,
  comparisonId = null,
  onComparisonOpened,
  onOpenCompare,
}: {
  initialAgent?: string
  // Opens straight onto this run's report, for example from a point on the Trends tab.
  initialRunId?: string | null
  importedBlueprint: ImportedBlueprint | null
  // The committed report that includes this agent, if any.
  referenceReportFor: (agentId: string) => string | undefined
  onOpenReference: (reportId: string, agentId: string) => void
  onOpenChat: (agentId: string) => void
  chatLink?: ChatLinkActions
  draft?: BenchmarkDraft
  onDraftChange?: (draft: BenchmarkDraft) => void
  stage?: 'configure'
  onContinue?: () => void
  onRunOpened: (runId: string, questions?: SubmittedQuestion[]) => void
  onRunEvidence?: (run: EvaluateRun) => void
  onSavedRunOpened: (runId: string, target: string) => void
  // A Benchmark over several targets, followed on this page until it can open in Compare.
  comparisonId?: string | null
  onComparisonOpened?: (comparisonId: string) => void
  onOpenCompare?: (selection: ComparisonOpen) => void
}) {
  const agentId = useId()
  const versionId = useId()
  const questionsId = useId()
  const questionsHintId = useId()
  const blockId = useId()
  const planId = useId()
  const keepTextHintId = useId()
  const repeatsId = useId()
  const repeatsHintId = useId()
  const compatibleDraft =
    !initialAgent || initialAgent === draft?.agent ? draft : undefined
  const [pickedAgent, setPickedAgent] = useState(
    initialAgent || compatibleDraft?.agent || '',
  )
  const [pickedVersion, setPickedVersion] = useState(
    compatibleDraft?.version ?? '',
  )
  const [pickedSet, setPickedSet] = useState(compatibleDraft?.testSet ?? '')
  const [questionText, setQuestionText] = useState(
    compatibleDraft?.questions ?? '',
  )
  const [expectedPoints, setExpectedPoints] = useState<Map<string, string>>(
    () => compatibleDraft?.expectedPoints ?? new Map(),
  )
  const [suite, setSuite] = useState<SuiteChoice | null>(
    compatibleDraft?.suite ?? null,
  )
  const runId = initialRunId || null
  const [starting, setStarting] = useState(false)
  const [keepText, setKeepText] = useState(false)
  const [repeats, setRepeats] = useState(compatibleDraft?.repeats ?? 1)
  const [benchmark, setBenchmark] = useState(
    compatibleDraft?.benchmark ?? false,
  )
  const [qualityScores, setQualityScores] = useState(
    compatibleDraft?.qualityScores ?? false,
  )
  const qualityHintId = useId()
  const runTypeId = useId()
  const benchmarkRepeatsId = useId()
  const compareHintId = useId()
  const baselineId = useId()
  const [extraTargets, setExtraTargets] = useState<string[]>(
    compatibleDraft?.compareWith ?? [],
  )
  const [baselineTarget, setBaselineTarget] = useState(
    compatibleDraft?.baseline ?? '',
  )
  const [extraSets, setExtraSets] = useState<Record<string, TestSet[] | null>>(
    {},
  )
  const [startError, setStartError] = useState('')
  const [savedKey, setSavedKey] = useState(0)
  const [suitesSaved, setSuitesSaved] = useState(0)
  const headingRef = useRef<HTMLHeadingElement>(null)

  const agents = useEvaluateAgents(true)
  const foundryAgents = useFoundryAgents(runId === null)
  const endpoints = useCustomerEndpoints(runId === null)
  const status = useEvaluateStatus(true)
  const list: EvaluateAgent[] = [
    ...(agents.value ?? []),
    ...(foundryAgents.value ?? []).map((item): EvaluateAgent => ({
      id: `foundry:${item.name}`,
      label: item.name,
      kind: 'foundry',
      testSetIds: ['custom'],
    })),
    ...(endpoints.value ?? []).map((item): EvaluateAgent => ({
      id: item.id,
      label: item.label,
      kind: 'endpoint',
      testSetIds: ['custom'],
    })),
    ...(importedBlueprint
      ? [
          {
            id: 'imported-blueprint',
            label: `${importedBlueprint.spec.name} (instructions-only test)`,
            kind: 'imported' as const,
            testSetIds: ['custom'],
          },
        ]
      : []),
  ]
  // Where the Lab copy and the Foundry copy of one agent are both listed, a quiet tag tells them apart.
  const agentKey = (item: EvaluateAgent) =>
    item.kind === 'foundry' ? item.id : item.label
  const place = placeTags(list.map(agentKey))
  const optionName = (item: EvaluateAgent) =>
    [agentDisplayName(item.label), place(agentKey(item))]
      .filter(Boolean)
      .join(' · ')
  const endpointPending = isEndpoint(pickedAgent) && !endpoints.value
  const agent: EvaluateAgent | undefined =
    list.find((item) => item.id === pickedAgent) ??
    (pickedAgent.startsWith('foundry:') || endpointPending
      ? undefined
      : list[0])
  const endpoint = endpoints.value?.find((item) => item.id === agent?.id)
  const foundry = agent?.kind === 'foundry'
  const foundryName = foundry ? agent.label : ''
  const foundryRecord = foundryAgents.value?.find(
    (item) => item.name === foundryName,
  )
  const versions = useFoundryVersions(runId ? '' : foundryName)
  const version = pickedVersion
    ? versions.value?.find((item) => item.version === pickedVersion)
    : (versions.value?.find(
        (item) =>
          item.version === foundryRecord?.latestVersion && item.runnable,
      ) ??
      versions.value?.find((item) => item.runnable) ??
      versions.value?.find(
        (item) => item.version === foundryRecord?.latestVersion,
      ) ??
      versions.value?.[0])
  const target = foundry
    ? version?.runnable
      ? foundryTarget(foundryName, version.version)
      : ''
    : (agent?.id ?? '')
  useEffect(() => {
    if (runId) return
    onDraftChange?.({
      agent: agent?.id ?? pickedAgent,
      version: version?.version ?? pickedVersion,
      testSet: pickedSet,
      questions: questionText,
      expectedPoints,
      suite,
      repeats,
      benchmark,
      compareWith: extraTargets,
      baseline: baselineTarget,
      qualityScores,
    })
  }, [
    runId,
    agent?.id,
    version?.version,
    pickedAgent,
    pickedVersion,
    pickedSet,
    questionText,
    expectedPoints,
    suite,
    repeats,
    benchmark,
    extraTargets,
    baselineTarget,
    qualityScores,
    onDraftChange,
  ])
  const unknownRequested =
    !!initialAgent &&
    agents.value !== null &&
    !endpointPending &&
    !list.some((item) => item.id === initialAgent) &&
    pickedAgent === initialAgent
  const testSets = useTestSets(target)
  const sets = testSets.value ?? []
  const set =
    sets.find((item) => item.id === pickedSet) ??
    (benchmark
      ? (sets.find((item) => item.id === 'standard') ??
        sets.find((item) => item.own))
      : sets[0])
  const saved = useSavedRuns(runId === null, String(savedKey))

  const own = set?.own ?? null
  // A saved suite replaces the typed questions; the server reads its questions by reference.
  const chosenSuite = own ? suite : null
  const questions = own && !chosenSuite ? ownQuestions(questionText) : []
  const questionCount = chosenSuite ? chosenSuite.caseCount : questions.length
  const questionIssue = chosenSuite ? '' : questionsProblem(questions, own)
  // Repeats are a Quick Check option: each of your questions asked again, in a new conversation every time.
  // A requested Benchmark must never silently become a one-pass run.
  const canBenchmark = set?.id === 'standard' || !!chosenSuite
  const needsFixedSet = benchmark && !canBenchmark
  const isBenchmark = canBenchmark && benchmark
  const minRepeats = benchmarkFloor(status.value)
  const asked = isBenchmark
    ? Math.max(repeats, minRepeats)
    : foundry && own
      ? repeats
      : 1
  const benchmarkRepeatChoices = Array.from(
    { length: MAX_REPEATS - minRepeats + 1 },
    (_, offset) => minRepeats + offset,
  )
  // A Benchmark can also ask the same questions of up to 3 more targets, one after another.
  const compareCandidates: { id: string; label: string }[] =
    !isBenchmark || !target || !set || agent?.kind === 'imported'
      ? []
      : [
          ...(foundry && chosenSuite
            ? (versions.value ?? [])
                .filter(
                  (item) => item.runnable && item.version !== version?.version,
                )
                .map((item) => ({
                  id: foundryTarget(foundryName, item.version),
                  label: `${agentDisplayName(foundryName)} v${item.version}`,
                }))
            : []),
          ...(chosenSuite
            ? (foundryAgents.value ?? [])
                .filter(
                  (item) => item.name !== foundryName && item.latestVersion,
                )
                .map((item) => ({
                  id: foundryTarget(item.name, item.latestVersion),
                  label: `${agentDisplayName(item.name)} v${item.latestVersion}`,
                }))
            : []),
          ...list
            .filter(
              (item) =>
                item.id !== target &&
                (item.kind === 'library' ||
                  item.kind === 'own' ||
                  item.kind === 'endpoint') &&
                item.testSetIds.includes(set.id),
            )
            .map((item) => ({ id: item.id, label: optionName(item) })),
        ]
  const extras = extraTargets.filter((id) =>
    compareCandidates.some((item) => item.id === id),
  )
  const comparing = extras.length > 0
  const missingTarget = isBenchmark && extras.length !== extraTargets.length
  const allTargets = [target, ...extras]
  const baseline = allTargets.includes(baselineTarget) ? baselineTarget : target
  const targetLabel = (id: string) =>
    id === target
      ? foundry
        ? `${agentDisplayName(foundryName)} v${version?.version ?? ''}`
        : agent
          ? optionName(agent)
          : id
      : (compareCandidates.find((item) => item.id === id)?.label ?? id)
  const extrasKey = extras.join(',')
  useEffect(() => {
    if (!extrasKey) return
    const abort = new AbortController()
    for (const id of extrasKey.split(',')) {
      void fetchTestSets(id, abort.signal)
        .then((found) => setExtraSets((before) => ({ ...before, [id]: found })))
        .catch(() => {
          if (!abort.signal.aborted)
            setExtraSets((before) => ({ ...before, [id]: null }))
        })
    }
    return () => abort.abort()
  }, [extrasKey])
  const targets = allTargets.flatMap((id) => {
    const found =
      id === target ? set : extraSets[id]?.find((item) => item.id === set?.id)
    return found ? [{ id, set: found }] : []
  })
  const extrasMissing = extras.some(
    (id) =>
      extraSets[id] !== undefined && !targets.some((item) => item.id === id),
  )
  const estimate =
    !needsFixedSet && !missingTarget && targets.length === allTargets.length
      ? sumEstimates(
          targets.map((item) => estimateFor(item.set, questionCount, asked)),
        )
      : null
  const cases = own ? questionCount : (set?.caseCount ?? 0)
  const answers = cases * asked
  const qualityOption = status.value?.qualityScores
  // Quality scores are for a single-target run; a Benchmark over several targets doesn't offer them.
  const withQuality = qualityScores && !!qualityOption?.available && !comparing
  const qualityUsd = withQuality
    ? qualityUsdAtMost(set?.qualityEstimate, answers, qualityOption)
    : null
  const blocked = blockedStart(
    status.value,
    estimate,
    answers * allTargets.length,
    qualityUsd,
    withQuality,
  )
  const advice =
    isBenchmark && status.value && estimate
      ? benchmarkAdvice(
          status.value,
          targets,
          baseline,
          cases,
          asked,
          withQuality
            ? qualityUsdAtMost(set?.qualityEstimate, 1, qualityOption)
            : 0,
        )
      : null
  const reservation =
    estimate?.usdAtMost == null || (withQuality && qualityUsd === null)
      ? null
      : estimate.usdAtMost + (qualityUsd ?? 0)
  const cap = status.value?.perRunCapUsd
  const showBlock =
    blocked &&
    !(
      advice &&
      (blocked.problem === 'over_budget' || blocked.problem === 'no_list_price')
    )
  const switchToCheck = () => {
    if (set) setPickedSet(set.id)
    setBenchmark(false)
    setRepeats(1)
    setStartError('')
  }
  const labelFor = (id: string) =>
    agentDisplayName(
      id.startsWith('foundry:')
        ? id.slice('foundry:'.length)
        : (list.find((item) => item.id === id)?.label ?? id),
    )
  const savedPlace = placeTags((saved.value ?? []).map((item) => item.agent))
  const savedName = (agent: string, label: string) =>
    savedPlace(agent)
      ? agentDisplayName((label || labelFor(agent)).replace(/@\d+$/, ''))
      : agentDisplayName(label || labelFor(agent))
  const reportId = agent ? referenceReportFor(agent.id) : undefined
  const importedIssue =
    agent?.kind === 'imported' &&
    (importedBlueprint?.spec.instructions.trim().length ?? 0) < 10
      ? 'The imported instructions need at least 10 characters for this test run.'
      : ''
  const configured =
    !!target &&
    !!set &&
    !needsFixedSet &&
    !missingTarget &&
    advice?.compatible !== false &&
    !questionIssue &&
    !(own && !questionCount)
  const ready =
    configured &&
    !!status.value &&
    (!benchmark || cap != null) &&
    !importedIssue &&
    !blocked &&
    !starting &&
    !!estimate

  const back = () => {
    onRunOpened('')
    setSavedKey((value) => value + 1)
    requestAnimationFrame(() => headingRef.current?.focus())
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (stage === 'configure') {
      if (configured) onContinue?.()
      return
    }
    if (!agent || !set || !ready) return
    setStarting(true)
    setStartError('')
    if (comparing) {
      void startComparison({
        targets: allTargets,
        testSetId: set.id,
        repeats: asked,
        baseline,
        ...(chosenSuite
          ? {
              suite: {
                id: chosenSuite.id,
                version: chosenSuite.version,
                fingerprint: chosenSuite.fingerprint,
              },
            }
          : {}),
      })
        .then((id) => onComparisonOpened?.(id))
        .catch((problem) => {
          setStartError(
            problemText(
              problem,
              'The comparison did not start. Nothing was run.',
            ),
          )
        })
        .finally(() => setStarting(false))
      return
    }
    const submitted = questions.map((question) => ({
      question,
      expectedPoint: normalizeTypedCheckPhrase(
        expectedPoints.get(question) ?? '',
      ),
    }))
    void startRun(
      target,
      set.id,
      submitted.map((item) => (item.expectedPoint ? item : item.question)),
      agent.kind === 'imported' && importedBlueprint
        ? {
            name: importedBlueprint.spec.name,
            instructions: importedBlueprint.spec.instructions,
          }
        : undefined,
      chosenSuite
        ? {
            id: chosenSuite.id,
            version: chosenSuite.version,
            fingerprint: chosenSuite.fingerprint,
          }
        : undefined,
      keepText && !!status.value?.keepText?.signedIn,
      asked,
      isBenchmark,
      withQuality,
    )
      .then((id) => {
        onRunOpened(id, own ? submitted : undefined)
      })
      .catch((problem) => {
        setStartError(
          problem instanceof EvaluateError && problem.problem
            ? withQuality && problem.problem === 'over_budget'
              ? qualityOverBudget
              : problemText(problem, '')
            : problemText(problem, 'The run did not start. Nothing was run.'),
        )
      })
      .finally(() => setStarting(false))
  }

  return (
    <main className="secondary-view experiments-view eval-view">
      <div className="section-heading">
        <h1 ref={headingRef} tabIndex={-1}>
          {stage === 'configure' ? 'Configure your check' : crumbs.evaluate[1]}
        </h1>
        {!runId && (
          <p>
            {foundry
              ? 'Pick a deployed version and check a few answers, reply times and estimated token costs.'
              : 'Pick an agent, run a test set, and see how it does on quality, speed and cost.'}
          </p>
        )}
      </div>
      {comparisonId && !runId ? (
        <ComparisonProgress
          key={comparisonId}
          comparisonId={comparisonId}
          onBack={back}
          onOpenCompare={(selection) => onOpenCompare?.(selection)}
        />
      ) : runId ? (
        <RunPanel
          key={runId}
          runId={runId}
          agentLabel={labelFor}
          onBack={back}
          onEvidence={onRunEvidence}
          chatLink={chatLink}
        />
      ) : (
        <>
          {status.value && !status.value.enabled && (
            <p className="exp-notice eval-availability" role="status">
              Running evaluations is not enabled in this Lab. Reference reports
              remain available in <a href="#experiments">Results</a>.
            </p>
          )}
          <form className="eval-form" onSubmit={submit} noValidate>
            {stage !== 'configure' ? (
              <RunSummary
                loading={!agents.value && !agents.error}
                targets={allTargets.filter(Boolean).map((id) => ({
                  id,
                  label: targetLabel(id),
                  baseline: comparing && id === baseline,
                }))}
                questions={
                  !set
                    ? ''
                    : chosenSuite
                      ? `${chosenSuite.name} \u00b7 version ${chosenSuite.version} \u00b7 ${countLabel(chosenSuite.caseCount, 'question')}`
                      : own
                        ? `Your own questions \u00b7 ${countLabel(questions.length, 'question')}`
                        : `${set.label} \u00b7 ${countLabel(set.caseCount, 'question')}`
                }
                runType={
                  needsFixedSet
                    ? 'Benchmark · choose Standard checks or a saved suite'
                    : isBenchmark
                      ? `Benchmark \u00b7 each question asked ${asked} times, every answer counted`
                      : `${foundry ? 'Quick Check' : 'One pass'} \u00b7 each question asked ${asked === 1 ? 'once' : `${asked} times`}`
                }
                note={
                  set && !canBenchmark && own
                    ? 'Typed questions can\u2019t be compared. Save them as a suite to run a Benchmark you can compare.'
                    : ''
                }
                onRetry={
                  agents.error
                    ? agents.retry
                    : target && testSets.error
                      ? testSets.retry
                      : undefined
                }
                problem={
                  agents.error
                    ? agents.error
                    : !agents.value
                      ? ''
                      : !list.length
                        ? 'No agents can be evaluated in this Lab yet.'
                        : !target
                          ? foundry
                            ? 'Choose a version Quick Check can run.'
                            : 'Choose an agent.'
                          : testSets.error
                            ? testSets.error
                            : testSets.value && !sets.length
                              ? 'This agent has no test sets yet, so it cannot be evaluated here.'
                              : importedIssue ||
                                questionIssue ||
                                (own && !questionCount
                                  ? 'Add at least one question.'
                                  : '')
                }
              />
            ) : (
              <div className="eval-configuration">
                <section
                  className="eval-step"
                  aria-labelledby="eval-step-agent"
                >
                  <h2 id="eval-step-agent">
                    <span className="eval-number" aria-hidden="true">
                      1
                    </span>
                    Choose an agent
                  </h2>
                  {agents.error && (
                    <Problem text={agents.error} onRetry={agents.retry} />
                  )}
                  {!list.length && !agents.error && !agents.value ? (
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
                            if (
                              foundry ||
                              endpoint ||
                              event.target.value.startsWith('foundry:') ||
                              isEndpoint(event.target.value)
                            ) {
                              setQuestionText('')
                              setExpectedPoints(new Map())
                            }
                            setPickedAgent(event.target.value)
                            setPickedVersion('')
                            setPickedSet(benchmark ? 'standard' : '')
                            setStartError('')
                          }}
                        >
                          {!agent && (
                            <option value="" disabled>
                              Choose an agent
                            </option>
                          )}
                          {list.some((item) => item.kind === 'library') && (
                            <optgroup label="Lab sample agents (run by the Lab)">
                              {list
                                .filter((item) => item.kind === 'library')
                                .map((item) => (
                                  <option key={item.id} value={item.id}>
                                    {optionName(item)}
                                  </option>
                                ))}
                            </optgroup>
                          )}
                          {list.some((item) => item.kind === 'own') && (
                            <optgroup label="Your Lab agents">
                              {list
                                .filter((item) => item.kind === 'own')
                                .map((item) => (
                                  <option key={item.id} value={item.id}>
                                    {optionName(item)}
                                  </option>
                                ))}
                            </optgroup>
                          )}
                          {!!foundryAgents.value?.length && (
                            <optgroup label="Your Foundry agents">
                              {foundryAgents.value.map((item) => (
                                <option
                                  key={item.name}
                                  value={`foundry:${item.name}`}
                                  title={item.name}
                                >
                                  {agentDisplayName(item.name)} ·{' '}
                                  {place(
                                    `foundry:${item.name}@${(item.name === foundryName && version?.version) || item.latestVersion}`,
                                  ) ??
                                    `Foundry ${
                                      item.kind === 'prompt'
                                        ? 'prompt agent'
                                        : item.kind === 'hosted'
                                          ? 'hosted agent'
                                          : 'agent'
                                    }`}
                                </option>
                              ))}
                            </optgroup>
                          )}
                          {!!endpoints.value?.length && (
                            <optgroup label="Customer endpoints">
                              {endpoints.value.map((item) => (
                                <option key={item.id} value={item.id}>
                                  {item.label.replace(
                                    /^Customer endpoint: /,
                                    '',
                                  )}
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
                      {list.some((item) => item.kind === 'library') &&
                        !!foundryAgents.value?.length && (
                          <p className="eval-hint">
                            Lab sample agents run inside the Lab. Your Foundry
                            agents are called in your Foundry project, including
                            any samples you deployed there, so the same agent
                            can appear in both lists.
                          </p>
                        )}
                      {agent?.kind === 'imported' && (
                        <p className="eval-hint">
                          This tests the imported instructions only, without the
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
                      {(agent?.kind === 'library' || agent?.kind === 'own') && (
                        <p className="eval-links">
                          <button
                            type="button"
                            className="inline-link"
                            onClick={() => onOpenChat(agent.id)}
                          >
                            <MessageSquare size={13} aria-hidden="true" />
                            Chat with {agentDisplayName(agent.label)}
                          </button>
                          {reportId && (
                            <button
                              type="button"
                              className="inline-link"
                              onClick={() =>
                                onOpenReference(reportId, agent.id)
                              }
                            >
                              See its reference report
                            </button>
                          )}
                        </p>
                      )}
                    </>
                  )}
                  {foundryAgents.error ? (
                    <Problem
                      text={foundryAgents.error}
                      onRetry={foundryAgents.retry}
                      retryLabel="Reload Foundry agents"
                    />
                  ) : !foundryAgents.value ? (
                    <p className="eval-hint" role="status">
                      Loading Foundry agents&hellip;
                    </p>
                  ) : !foundryAgents.value.length ? (
                    <p className="eval-hint">
                      No agents in the connected Foundry project. Choose a Lab
                      agent here, or deploy a Prompt agent in Foundry first.
                    </p>
                  ) : null}
                  {endpoints.error && (
                    <Problem
                      text={endpoints.error}
                      onRetry={endpoints.retry}
                      retryLabel="Reload customer endpoints"
                    />
                  )}
                  {endpoint && (
                    <>
                      <p className="eval-hint">
                        The Lab sends each question to this customer-run API and
                        reads only the final reply. This is not practice mode,
                        so use questions the endpoint owner has approved.
                      </p>
                      <EndpointReadiness endpoint={endpoint} />
                    </>
                  )}
                  {foundry && (
                    <>
                      <p className="eval-hint">
                        Quick Check runs the deployed version live without
                        republishing it. This is not practice mode.
                      </p>
                      {versions.error ? (
                        <Problem
                          text={versions.error}
                          onRetry={versions.retry}
                          retryLabel="Reload versions"
                        />
                      ) : !versions.value ? (
                        <p className="eval-hint" role="status">
                          Loading Foundry versions&hellip;
                        </p>
                      ) : !versions.value.length ? (
                        <p className="eval-hint">
                          No released versions. Choose another agent or release
                          a version in Foundry.
                        </p>
                      ) : (
                        <div className="eval-field">
                          <label htmlFor={versionId}>Foundry version</label>
                          <select
                            id={versionId}
                            value={version?.version ?? ''}
                            onChange={(event) => {
                              setPickedVersion(event.target.value)
                              setStartError('')
                            }}
                          >
                            {!version && (
                              <option value="" disabled>
                                Choose another version
                              </option>
                            )}
                            {versions.value.map((item) => (
                              <option key={item.version} value={item.version}>
                                {item.version}
                                {item.version === foundryRecord?.latestVersion
                                  ? ' (latest)'
                                  : ''}
                                {item.model ? ` · ${item.model}` : ''}
                                {item.runnable ? '' : ' · can’t run'}
                              </option>
                            ))}
                          </select>
                          {!version ? (
                            <p className="eval-hint" role="status">
                              The selected version is no longer listed.
                            </p>
                          ) : (
                            <FoundryReadiness
                              project={status.value?.foundryProject ?? ''}
                              agent={foundryName}
                              version={version}
                            />
                          )}
                        </div>
                      )}
                    </>
                  )}
                </section>

                {(!foundry || !own) && (
                  <section
                    className="eval-step"
                    aria-labelledby="eval-step-set"
                  >
                    <h2 id="eval-step-set">
                      <span className="eval-number" aria-hidden="true">
                        2
                      </span>
                      {foundry ? 'Review the check' : 'Choose a test set'}
                    </h2>
                    {foundry && !target ? (
                      <p className="exp-quiet">
                        Choose a version Quick Check can run to continue.
                      </p>
                    ) : !agent ? (
                      <p className="exp-quiet">Choose an agent first.</p>
                    ) : testSets.error ? (
                      <Problem text={testSets.error} onRetry={testSets.retry} />
                    ) : !testSets.value ? (
                      <p className="exp-quiet" role="status">
                        {foundry
                          ? 'Checking whether this version can run…'
                          : 'Loading test sets…'}
                      </p>
                    ) : !sets.length ? (
                      <p className="exp-quiet">
                        This agent has no test sets yet, so it cannot be
                        evaluated here.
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
                )}

                {own && (
                  <section
                    className="eval-step"
                    aria-labelledby="eval-step-own"
                  >
                    <h2 id="eval-step-own">
                      <span className="eval-number" aria-hidden="true">
                        {foundry ? 2 : 3}
                      </span>
                      Write your questions
                    </h2>
                    {foundry && (
                      <p className="eval-hint">
                        This check can show answer matches, reply times and
                        reported usage. It does not inspect tool actions or
                        internal traces.
                      </p>
                    )}
                    {agent && (
                      <DraftPanel
                        key={`${agent.id}@${version?.version ?? ''}`}
                        agentId={agent.id}
                        needsInstructions={
                          agent.kind === 'imported' ||
                          agent.kind === 'foundry' ||
                          agent.kind === 'endpoint'
                        }
                        presetInstructions={
                          agent.kind === 'imported'
                            ? importedBlueprint?.spec.instructions
                            : version?.instructions
                        }
                        presetFrom={
                          foundry && version?.instructions
                            ? `version ${version.version} of this prompt agent`
                            : undefined
                        }
                        onSaved={(next) => {
                          setSuite(next)
                          setStartError('')
                          setSuitesSaved((value) => value + 1)
                        }}
                      />
                    )}
                    <SuitePanel
                      own={own}
                      refreshKey={suitesSaved}
                      suite={chosenSuite}
                      onUseSuite={(next) => {
                        setSuite(next)
                        setStartError('')
                      }}
                      onUseQuestions={(items) => {
                        setQuestionText(
                          items.map((item) => item.question).join('\n'),
                        )
                        setExpectedPoints(
                          new Map(
                            items
                              .filter((item) => item.expectedPoint)
                              .map((item) => [
                                item.question,
                                item.expectedPoint,
                              ]),
                          ),
                        )
                      }}
                    />
                    {!chosenSuite && (
                      <>
                        <div className="eval-field">
                          <label
                            htmlFor={questionsId}
                            className="visually-hidden"
                          >
                            Your own test questions
                          </label>
                          <textarea
                            id={questionsId}
                            rows={4}
                            value={questionText}
                            placeholder="One question per line"
                            aria-describedby={questionsHintId}
                            aria-invalid={questionIssue ? true : undefined}
                            onChange={(event) =>
                              setQuestionText(event.target.value)
                            }
                          />
                          <p
                            id={questionsHintId}
                            className={`eval-hint${questionIssue ? ' eval-hint-bad' : ''}`}
                          >
                            {questionIssue ||
                              `Up to ${own.max} questions, one on each line. ${questions.length} added.`}
                          </p>
                          {foundry && !questionText.trim() && (
                            <p className="eval-hint">
                              <button
                                type="button"
                                className="inline-link"
                                onClick={() => {
                                  const starters = starterQuestions.slice(
                                    0,
                                    own.max,
                                  )
                                  setQuestionText(starters.join('\n'))
                                  // Starter questions only check for an answer, so drop any point left from earlier text.
                                  setExpectedPoints((points) => {
                                    const next = new Map(points)
                                    for (const question of starters)
                                      next.delete(question)
                                    return next
                                  })
                                }}
                              >
                                Use starter questions
                              </button>{' '}
                              for a first run. They only check that the agent
                              answers; add your own questions and the words each
                              answer must contain to test what matters.
                            </p>
                          )}
                        </div>
                        {questions.length > 0 && (
                          <p
                            id={`${questionsId}-literal-help`}
                            className="eval-hint"
                          >
                            {literalCheckHelp}
                          </p>
                        )}
                        {questions.slice(0, own.max).map((question, index) => (
                          <div className="eval-field" key={question}>
                            <label htmlFor={`${questionsId}-point-${index}`}>
                              {literalCheckLabel} for question {index + 1}{' '}
                              (optional)
                            </label>
                            <input
                              type="text"
                              id={`${questionsId}-point-${index}`}
                              aria-describedby={`${questionsId}-literal-help ${questionsId}-preview-${index}`}
                              value={expectedPoints.get(question) ?? ''}
                              maxLength={own.maxCharacters}
                              onChange={(event) => {
                                const value = event.target.value
                                setExpectedPoints((points) =>
                                  new Map(points).set(question, value),
                                )
                              }}
                            />
                            <LiteralCheckPreview
                              id={`${questionsId}-preview-${index}`}
                              phrase={normalizeTypedCheckPhrase(
                                expectedPoints.get(question) ?? '',
                              )}
                            />
                          </div>
                        ))}
                      </>
                    )}
                  </section>
                )}
                {set && !needsFixedSet && (
                  <div className="eval-step eval-run-step">
                    {canBenchmark ? (
                      <fieldset
                        className="eval-run-type"
                        aria-describedby={runTypeId}
                      >
                        <legend>How to run it</legend>
                        <div className="eval-run-options">
                          <label className="eval-run-option">
                            <input
                              type="radio"
                              name="eval-run-type"
                              checked={!isBenchmark}
                              onChange={switchToCheck}
                            />
                            <span className="visually-hidden">Run type: </span>
                            {foundry ? 'Quick Check' : 'One pass'}
                          </label>
                          <label className="eval-run-option">
                            <input
                              type="radio"
                              name="eval-run-type"
                              checked={isBenchmark}
                              onChange={() => {
                                setBenchmark(true)
                                setRepeats(Math.max(repeats, minRepeats))
                                setStartError('')
                              }}
                            />
                            <span className="visually-hidden">Run type: </span>
                            Benchmark
                          </label>
                          {isBenchmark && (
                            <span className="eval-repeats">
                              <label htmlFor={benchmarkRepeatsId}>
                                Repeats
                              </label>
                              <select
                                id={benchmarkRepeatsId}
                                value={asked}
                                onChange={(event) =>
                                  setRepeats(Number(event.target.value))
                                }
                              >
                                {benchmarkRepeatChoices.map((count) => (
                                  <option key={count} value={count}>
                                    {count} times
                                  </option>
                                ))}
                              </select>
                            </span>
                          )}
                        </div>
                        <p id={runTypeId} className="eval-hint">
                          {isBenchmark
                            ? `Asks ${questionCount || set?.caseCount || 0} questions \u00d7 ${asked} = ${(questionCount || set?.caseCount || 0) * asked} answers and counts every one, blocked and unanswered included. Benchmarks of one test set can be compared.`
                            : `Asks each question ${asked === 1 ? 'once' : `${asked} times`}${foundry ? ' and checks only answers that came back, so it can\u2019t be compared' : ''}. Choose Benchmark to compare versions.`}
                        </p>
                        {compareCandidates.length > 0 && (
                          <fieldset
                            className="eval-compare-targets"
                            aria-describedby={compareHintId}
                          >
                            <legend>Compare with other targets</legend>
                            <p id={compareHintId} className="eval-hint">
                              Pick up to {MAX_COMPARISON_TARGETS - 1} more. They
                              answer the same questions with the same repeats,
                              one after another, and the cost below covers all
                              of them. When they finish, the comparison opens in
                              Compare.
                            </p>
                            <ul>
                              {compareCandidates.map((item) => {
                                const picked = extras.includes(item.id)
                                return (
                                  <li key={item.id}>
                                    <label>
                                      <input
                                        type="checkbox"
                                        checked={picked}
                                        disabled={
                                          !picked &&
                                          extras.length >=
                                            MAX_COMPARISON_TARGETS - 1
                                        }
                                        onChange={(event) => {
                                          setStartError('')
                                          setExtraTargets(
                                            event.target.checked
                                              ? [...extras, item.id]
                                              : extras.filter(
                                                  (id) => id !== item.id,
                                                ),
                                          )
                                        }}
                                      />
                                      {item.label}
                                    </label>
                                  </li>
                                )
                              })}
                            </ul>
                            {comparing && (
                              <div className="eval-field">
                                <label htmlFor={baselineId}>Baseline</label>
                                <select
                                  id={baselineId}
                                  value={baseline}
                                  onChange={(event) =>
                                    setBaselineTarget(event.target.value)
                                  }
                                >
                                  {allTargets.map((id) => (
                                    <option key={id} value={id}>
                                      {targetLabel(id)}
                                    </option>
                                  ))}
                                </select>
                              </div>
                            )}
                          </fieldset>
                        )}
                      </fieldset>
                    ) : (
                      set && (
                        <p className="eval-hint eval-run-type-note">
                          {own
                            ? `${foundry ? 'Typed questions run as a Quick Check and' : 'Typed questions'} can’t be compared. Save them as a suite to run a Benchmark you can compare.`
                            : 'Benchmarks need the Standard checks or a saved suite.'}
                        </p>
                      )
                    )}
                  </div>
                )}
              </div>
            )}

            <section
              className="eval-step eval-estimate"
              aria-labelledby="eval-step-cost"
            >
              <h2 id="eval-step-cost">
                <span className="eval-number" aria-hidden="true">
                  {stage !== 'configure' ? 2 : own && !foundry ? 4 : 3}
                </span>
                Check the cost, then start
              </h2>
              {stage === 'configure' && foundry && own && !benchmark && (
                <div className="eval-field eval-repeats">
                  <label htmlFor={repeatsId}>Ask each question</label>
                  <select
                    id={repeatsId}
                    value={repeats}
                    aria-describedby={repeatsHintId}
                    onChange={(event) => {
                      setRepeats(Number(event.target.value))
                      setStartError('')
                    }}
                  >
                    {Array.from({ length: MAX_REPEATS }, (_, offset) => (
                      <option key={offset + 1} value={offset + 1}>
                        {offset === 0 ? 'Once' : `${offset + 1} times`}
                      </option>
                    ))}
                  </select>
                  <p id={repeatsHintId} className="eval-hint">
                    {repeats === 1
                      ? 'Ask two or more times to see whether answers hold up. The scorecard shows how often each question got the same result.'
                      : `Each question is asked ${repeats} times, in a new conversation every time, so calls and cost below are ${repeats} times as high.`}
                  </p>
                </div>
              )}
              {needsFixedSet && set && (
                <div
                  className="exp-notice eval-notice"
                  id={planId}
                  role="status"
                >
                  A Benchmark needs Standard checks or a saved suite.{' '}
                  {own
                    ? 'Choose a saved suite or save your questions as a suite to compare them.'
                    : 'Choose Standard checks or open Your own questions to use a saved suite.'}{' '}
                  <button
                    type="button"
                    className="inline-link"
                    onClick={switchToCheck}
                  >
                    Switch to Quick Check
                  </button>
                </div>
              )}
              {missingTarget && (
                <div
                  className="exp-notice eval-notice"
                  id={planId}
                  role="status"
                >
                  Not all selected targets are available for these checks.{' '}
                  <button
                    type="button"
                    className="inline-link"
                    onClick={() => setExtraTargets(extras)}
                  >
                    Remove unavailable targets
                  </button>
                </div>
              )}
              {comparing && !missingTarget && (
                <p className="eval-hint">
                  For all {allTargets.length} targets together.
                </p>
              )}
              {comparing && !estimate && !missingTarget && (
                <p className="eval-hint" role="status">
                  {extrasMissing
                    ? 'The cost of another target did not load. Remove it or try again later.'
                    : 'Working out the cost for every target\u2026'}
                </p>
              )}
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
                  {withQuality && (
                    <div>
                      <dt>Quality scores, at most</dt>
                      <dd>
                        {qualityUsd === null
                          ? 'Not available'
                          : usdAtMost(qualityUsd)}
                      </dd>
                    </div>
                  )}
                  <div>
                    <dt>
                      {isBenchmark
                        ? 'Reservation'
                        : foundry
                          ? 'Token cost estimate for the cap'
                          : 'Most it could cost'}
                    </dt>
                    <dd>
                      {reservation === null
                        ? 'Not available'
                        : isBenchmark
                          ? planUsd(reservation)
                          : usdAtMost(reservation)}
                    </dd>
                  </div>
                  {isBenchmark && (
                    <div>
                      <dt>Run cap</dt>
                      <dd>{cap == null ? 'Not available' : planUsd(cap)}</dd>
                    </div>
                  )}
                </dl>
              ) : !comparing && !benchmark ? (
                <p className="exp-quiet">
                  Pick an agent and a test set to see the cost.
                </p>
              ) : null}
              {!!estimate?.usdLikely && !isBenchmark && (
                <p className="eval-hint">
                  {set?.likelyFromRuns
                    ? `Likely cost is this agent's measured cost per question in its last ${set.likelyFromRuns === 1 ? 'run' : `${set.likelyFromRuns} runs`}.`
                    : 'Likely cost assumes typical question and answer sizes; it is replaced by measured cost after a run.'}
                </p>
              )}
              {!isBenchmark &&
                estimate?.usdLikely === null &&
                blocked?.problem !== 'no_list_price' && (
                  <p className="eval-hint">
                    This agent&rsquo;s model has no list price, so the Lab
                    cannot work out a cost.
                  </p>
                )}
              {!benchmark &&
                status.value?.perRunCapUsd != null &&
                estimate?.usdAtMost !== null && (
                  <p className="eval-hint">
                    {foundry ? (
                      `The Lab checks its ${usdOrUnknown(status.value.perRunCapUsd)} token-cost cap before each question. Foundry tools may cost extra.`
                    ) : (
                      <>
                        A run stops by itself before it spends more than{' '}
                        {usdOrUnknown(status.value.perRunCapUsd)}.
                      </>
                    )}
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
              {showBlock && (
                <p
                  id={blockId}
                  role="status"
                  className={`exp-notice eval-notice eval-block-${blocked.problem}`}
                >
                  {blocked.text}
                  {blocked.problem === 'quality_unavailable' && (
                    <>
                      {' '}
                      <button
                        type="button"
                        className="inline-link"
                        onClick={testSets.retry}
                      >
                        Refresh the cost
                      </button>
                    </>
                  )}
                </p>
              )}
              {qualityOption &&
                !comparing &&
                !needsFixedSet &&
                !missingTarget && (
                  <div className="eval-quality-option">
                    <label>
                      <input
                        type="checkbox"
                        checked={withQuality}
                        disabled={!qualityOption.available}
                        onChange={(event) => {
                          setQualityScores(event.target.checked)
                          setStartError('')
                        }}
                        aria-describedby={qualityHintId}
                      />
                      Quality scores
                    </label>
                    <p id={qualityHintId} className="eval-hint">
                      {qualityOption.available
                        ? `Off by default. Adds Foundry’s built-in evaluators, judged by the ${qualityOption.judgeDeployment ?? 'judge'} deployment. The judge model is billed, and its cost counts toward the run’s cap. Foundry keeps the evaluation rows in your project. Scores are advisory and don’t change pass or fail.`
                        : qualityOption.reason ||
                          'Quality scores are not available in this Lab right now.'}
                    </p>
                    {withQuality && estimate && (
                      <p className="eval-hint">
                        The{' '}
                        {isBenchmark
                          ? 'reservation'
                          : foundry
                            ? 'estimate for the cap'
                            : 'most it could cost'}{' '}
                        includes quality scores. Likely cost is for the
                        agent&rsquo;s answers only.
                      </p>
                    )}
                  </div>
                )}
              {stage !== 'configure' &&
                !comparing &&
                status.value?.keepText && (
                  <div className="eval-keep-text">
                    <label>
                      <input
                        type="checkbox"
                        checked={keepText && status.value.keepText.signedIn}
                        disabled={!status.value.keepText.signedIn}
                        onChange={(event) => setKeepText(event.target.checked)}
                        aria-describedby={keepTextHintId}
                      />
                      Keep question and answer text for{' '}
                      {status.value.keepText.ttlHours} hours
                    </label>
                    <p id={keepTextHintId} className="eval-hint">
                      {status.value.keepText.signedIn
                        ? 'Off by default. Only you can read it, in the case details, and you can delete it. It stays in memory only and is never saved, exported or shown in presentations.'
                        : 'Sign in to keep text. It is kept only for the person who ran the check.'}
                    </p>
                  </div>
                )}
              {advice && status.value && (
                <RunPlan
                  id={planId}
                  status={status.value}
                  reservation={reservation}
                  targets={targets}
                  turns={answers * allTargets.length}
                  advice={advice}
                  targetLabel={targetLabel}
                  starting={starting}
                  onChoose={(choice) => {
                    setExtraTargets(choice.targets.slice(1))
                    setRepeats(choice.repeats)
                    setStartError('')
                  }}
                />
              )}
              {!benchmark && estimate && cases > 0 && (own || canBenchmark) && (
                <p className="eval-hint">
                  Exploratory only. A numeric verdict needs matching Benchmarks.
                </p>
              )}
              <div className="eval-actions">
                <button
                  type="submit"
                  className="eval-primary"
                  disabled={stage === 'configure' ? !configured : !ready}
                  aria-describedby={
                    [
                      showBlock || !status.value ? blockId : '',
                      advice || missingTarget || (set && needsFixedSet)
                        ? planId
                        : '',
                    ]
                      .filter(Boolean)
                      .join(' ') || undefined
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
                  {stage === 'configure'
                    ? 'Continue to Run'
                    : starting
                      ? 'Starting\u2026'
                      : comparing
                        ? 'Start comparison'
                        : benchmark
                          ? 'Start Benchmark'
                          : foundry
                            ? 'Start Quick Check'
                            : 'Start evaluation'}
                </button>
                <span className="eval-hint">
                  {foundry
                    ? 'Use non-sensitive questions with an agent approved for testing. Its configured tools can run.'
                    : 'You can stop a run at any time.'}
                </span>
              </div>
              {startError && <Problem text={startError} />}
            </section>
          </form>

          <section className="eval-saved" aria-labelledby="eval-saved-title">
            <h2 id="eval-saved-title">Runs in this Lab</h2>
            <p className="eval-hint">
              Runs you start here are saved in this Lab. The reference reports
              under Results are separate and stay as they are.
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
                      <strong title={item.agent}>
                        {savedName(item.agent, item.label)}
                      </strong>
                      {item.headline && <span>{item.headline}</span>}
                      <span className="eval-saved-meta">
                        <StateChip state={item.state} />
                        {savedPlace(item.agent) && (
                          <span>{savedPlace(item.agent)}</span>
                        )}
                        {item.finishedAt && (
                          <span>{when(item.finishedAt)}</span>
                        )}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="eval-secondary"
                      aria-label={`Open the run for ${savedName(item.agent, item.label)}`}
                      onClick={() => {
                        onSavedRunOpened(item.runId, item.agent)
                      }}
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
