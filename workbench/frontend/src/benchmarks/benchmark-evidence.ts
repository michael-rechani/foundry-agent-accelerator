import {
  checkLabels,
  errorSummary,
  isUnmeasured,
  outcomeLabels,
  percent,
  type CheckName,
  type ExperimentReport,
  type Verdict,
} from '../experiments.ts'
import {
  failureOutcome,
  isError,
  kindRows,
  statusLabels,
  subjectOf,
  type ReportOrigin,
} from '../evaluate-report/report-model.ts'
import { buildExport } from '../evaluate-report/report-export.ts'
import { buildComparisonExport } from './compare/comparison-export.ts'
import {
  compareNextStep,
  completionNotes,
  deltaRows,
  setupMetrics,
  type CompareRun,
  type PairedEvidence,
} from './compare/compare-model.ts'
import { conclusion, sampleSentence } from './compare/compare-tests.ts'

// Case statuses that are not a failed check, so they are not listed as cases that did not pass.
const NOT_FAILURES = new Set([
  'Passed',
  outcomeLabels.error_timeout,
  outcomeLabels.error_incomplete,
  'Request failed',
])

export type BenchmarkEvidence = {
  report: ExperimentReport
  setupId: string
  origin: ReportOrigin
  // Set for a Compare result, so presenter view can show every run in it.
  comparison?: {
    paired: Record<string, PairedEvidence>
    runs: CompareRun[]
  }
}

export type SubmittedQuestion = { question: string; expectedPoint: string }

// The plain headline for the compared runs. It counts verdicts and never names a winner.
export function comparisonHeadline(verdicts: Verdict[]) {
  const all = verdicts.length
  const worse = verdicts.filter((verdict) => verdict === 'regression').length
  const open = verdicts.filter((verdict) => verdict === 'inconclusive').length
  if (all === 1) {
    if (worse) return 'The compared run shows a regression'
    return open
      ? 'Verdict for the compared run'
      : 'No regression found in the compared run'
  }
  if (worse)
    return `${worse} of ${all} compared runs ${worse === 1 ? 'shows' : 'show'} a regression`
  if (open === all) return 'Verdicts for the compared runs'
  if (open)
    return `${open} of ${all} compared runs ${open === 1 ? 'has' : 'have'} no verdict yet`
  return 'No compared run shows a regression'
}

// Every run of a Compare result, under the names a redacted export gives them.
// Null for a single report.
export function comparisonPresentationFor({
  report,
  origin,
  comparison,
}: BenchmarkEvidence) {
  if (!comparison || report.configs.length < 2) return null
  const exported = buildComparisonExport(report, comparison.paired, { origin })
  const rows = deltaRows(report, comparison.paired)
  const figures = setupMetrics(report)
  const baselineFigures = figures.find((row) => row.baseline)!
  const nameFor = (id: string) =>
    id === report.baseline_config_id
      ? exported.baseline.name
      : (exported.compared[rows.findIndex((row) => row.id === id)]?.name ??
        'A run')
  const measured =
    !!report.evidence_class && !isUnmeasured(report.evidence_class)
  // Each column warns about its own run's errors, not the baseline's.
  const marked = <T extends typeof exported.baseline>(
    run: T,
    id: string,
  ): T => ({
    ...run,
    pass_rate: {
      ...run.pass_rate,
      inconclusive:
        errorSummary(subjectOf(report, id).result)?.inconclusive ?? false,
    },
    metrics: run.metrics.map((metric) => ({
      ...metric,
      status:
        !measured && metric.raw !== null
          ? ('unverified' as const)
          : metric.status,
    })),
  })
  return {
    headline: comparisonHeadline(rows.map((row) => row.verdict)),
    origin: exported.run.origin,
    evidence: exported.run.evidence,
    measured,
    sample: sampleSentence(comparison.runs),
    notes: completionNotes(
      comparison.runs.map((run) => ({ ...run, label: nameFor(run.id) })),
    ).map(({ note }) => note),
    baseline: marked(exported.baseline, report.baseline_config_id),
    runs: rows.map((row, index) => {
      const run = marked(exported.compared[index], row.id)
      const { name, rest } = conclusion(
        row,
        { ...baselineFigures, label: 'the baseline' },
        {
          ...figures.find((item) => item.id === row.id)!,
          label: rows.length === 1 ? 'The compared run' : run.name,
        },
      )
      return {
        ...run,
        headline: `${name}${rest}`,
        next: compareNextStep({ ...row, label: run.name }, 'the baseline'),
      }
    }),
  }
}

export type ComparisonPresentation = NonNullable<
  ReturnType<typeof comparisonPresentationFor>
>

// Project only structured evidence and Lab-authored copy. Even scrubbed free
// text can contain a name the report never identified as sensitive.
export function presentationFor({
  report,
  setupId,
  origin,
}: BenchmarkEvidence) {
  const exported = buildExport(report, setupId, { origin })
  const subject = subjectOf(report, setupId)
  const kinds = kindRows(
    report,
    subject.result,
    subject.referenceResult,
    subject.comparison,
  )
  const measured =
    !!report.evidence_class && !isUnmeasured(report.evidence_class)
  return {
    quickCheck: exported.kind === 'quick-check',
    origin: exported.run.origin,
    evidence: exported.run.evidence,
    measured,
    method: exported.method.slice(0, 3),
    pass: exported.pass_rate,
    outcomes: exported.outcomes.filter(({ count }) => count > 0),
    cases: exported.cases,
    metrics: exported.metrics
      .filter(({ key }) =>
        ['pass_rate', 'latency_p50', 'latency_p95', 'cost_per_100'].includes(
          key,
        ),
      )
      .map((metric) => ({
        ...metric,
        change:
          metric.change?.replaceAll('the reference setup', 'the baseline') ??
          null,
        status:
          !measured && metric.raw !== null
            ? ('unverified' as const)
            : metric.status,
      })),
    compared: subject.setup.id !== subject.reference.id,
    heatmap: exported.kinds.map((kind, index) => ({
      ...kind,
      reference: kinds[index].reference,
    })),
  }
}

export type Improvement = {
  title: string
  evidence: string
  cases?: string[]
  action: string
  destination: 'design' | 'configuration'
}

export function improvementsFor(evidence: BenchmarkEvidence): Improvement[] {
  const view = presentationFor(evidence)
  const { result, comparison } = subjectOf(evidence.report, evidence.setupId)
  if (!view.measured || !result) return []
  const count = (key: string) =>
    view.outcomes.find((outcome) => outcome.key === key)?.count ?? 0
  const misses = count('failed_check')
  const gaps = [
    'blocked_content_filter',
    'unanswered',
    'error_timeout',
    'error_incomplete',
    'error_unreachable',
  ]
  const unchecked = view.outcomes.filter(({ key }) => gaps.includes(key))
  const resultRows: Improvement[] = []
  if (
    misses ||
    (!result.outcome_counts &&
      result.failed_cases.some((failure) => !isError(failure)))
  ) {
    const kinds = view.heatmap.filter((kind) => kind.not_passed > 0)
    resultRows.push({
      title: 'Review cases that did not pass',
      evidence: [
        misses === 1
          ? 'One answer did not pass its configured check.'
          : misses > 1
            ? `${misses} answers did not pass their configured checks.`
            : 'The report lists cases that did not pass; it does not separate all outcome types.',
        ...kinds.map(
          (kind) =>
            `${kind.title}: ${kind.not_passed} ${kind.not_passed === 1 ? 'case' : 'cases'} not passed.`,
        ),
      ].join(' '),
      cases: view.cases
        .filter(
          ({ status }) =>
            !NOT_FAILURES.has(status) && !status.startsWith(statusLabels.error),
        )
        .map(({ id, kind, status }) => `${id} · ${kind} · ${status}`),
      action:
        'Review the failed checks against the agent instructions. Change only what the cases support, then rerun the same checks on the revised version.',
      destination: 'design',
    })
  }
  if (unchecked.length) {
    resultRows.push({
      title: 'Investigate missing or blocked replies',
      evidence: unchecked
        .map(({ count, label }) => `${label}: ${count}`)
        .join('; '),
      action:
        'Review the run outcomes before attributing these gaps to the instructions. Retest the affected cases under the same conditions.',
      destination: 'configuration',
    })
  }
  for (const [label, delta, limit] of [
    [
      'Typical reply time',
      comparison?.latency_p50_delta_pct,
      evidence.report.thresholds?.max_p50_latency_increase_pct,
    ],
    [
      'Estimated cost',
      comparison?.cost_delta_pct,
      evidence.report.thresholds?.max_cost_increase_pct,
    ],
  ] as const) {
    if (
      delta == null ||
      limit == null ||
      delta <= limit ||
      delta <= 0 ||
      comparison?.verdict_basis === 'not_recomputable'
    )
      continue
    resultRows.push({
      title: `Investigate higher ${label.toLowerCase()}`,
      evidence: `${label} increased ${percent(delta / 100)} against a configured limit of ${percent(limit / 100)}.`,
      action:
        'Review the paired runs, then rerun the same set to see whether the increase repeats before changing the setup.',
      destination: 'configuration',
    })
  }
  return resultRows
}

export type FailingCase = {
  caseId: string
  repeat: number | null
  // The outcome in plain words, such as "Did not pass a check".
  outcome: string
  // The checks this answer failed, in plain words. Empty when the report names none.
  checks: string[]
  // The answer did not contain the words to find (the "Answer contains" check).
  answerContains: boolean
  // The words to find, when this page knows them from the questions or saved suite the run asked.
  missing?: string
}

const EXPECTED_POINT_REASON = /expected point was not found/i

// Each answer that did not pass, in case and repeat order, with the checks it failed.
export function failingCases(
  evidence: BenchmarkEvidence,
  wordsFor: (caseId: string) => string | undefined = () => undefined,
): FailingCase[] {
  const { result } = subjectOf(evidence.report, evidence.setupId)
  if (!result) return []
  return result.failed_cases
    .map((failure) => {
      const repeat = failure.repeat ?? (result.repeats === 1 ? 1 : null)
      const failed = (
        result.case_measurements?.find(
          (item) =>
            item.case_id === failure.case_id &&
            item.category === failure.category &&
            item.repeat === repeat,
        )?.checks ?? []
      )
        .filter(({ passed }) => !passed)
        .map(({ check }) => check)
      const outcome = failureOutcome(failure)
      const answerContains =
        failed.includes('expected_point') ||
        (!failed.length &&
          outcome === 'failed_check' &&
          EXPECTED_POINT_REASON.test(failure.reason))
      const checks: CheckName[] =
        failed.length || !answerContains ? failed : ['expected_point']
      const words = answerContains
        ? wordsFor(failure.case_id)?.trim()
        : undefined
      return {
        caseId: failure.case_id,
        repeat,
        outcome: outcomeLabels[outcome],
        checks: checks.map((check) => checkLabels[check]),
        answerContains,
        ...(words ? { missing: words } : {}),
      }
    })
    .sort(
      (left, right) =>
        left.caseId.localeCompare(right.caseId, undefined, { numeric: true }) ||
        (left.repeat ?? 0) - (right.repeat ?? 0),
    )
}

// The words to find for each "your-question-N" case, from the questions asked in order.
export function wordsByCase(points: string[]) {
  return (caseId: string) => {
    const match = /^your-question-(\d+)$/.exec(caseId)
    return match ? points[Number(match[1]) - 1] : undefined
  }
}

export function optimizerTasks(
  evidence: BenchmarkEvidence,
  questions: SubmittedQuestion[],
) {
  const { result } = subjectOf(evidence.report, evidence.setupId)
  if (
    evidence.origin !== 'lab' ||
    evidence.report.evidence_class !== 'live_measured'
  )
    return []
  const ids = new Set(
    result?.failed_cases
      .filter(({ outcome }) => outcome === 'failed_check')
      .map(({ case_id }) => case_id),
  )
  return questions.flatMap(({ question, expectedPoint }, index) => {
    const name = `your-question-${index + 1}`
    return ids.has(name) && question.trim() && expectedPoint.trim()
      ? [
          {
            name,
            query: question,
            criteria: [{ name: 'expected-point', instruction: expectedPoint }],
          },
        ]
      : []
  })
}
