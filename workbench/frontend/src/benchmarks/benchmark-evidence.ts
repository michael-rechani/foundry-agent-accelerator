import {
  checkLabels,
  isUnmeasured,
  outcomeLabels,
  percent,
  type CheckName,
  type ExperimentReport,
} from '../experiments.ts'
import {
  failureOutcome,
  kindRows,
  subjectOf,
  type ReportOrigin,
} from '../evaluate-report/report-model.ts'
import { buildExport } from '../evaluate-report/report-export.ts'

export type BenchmarkEvidence = {
  report: ExperimentReport
  setupId: string
  origin: ReportOrigin
}

export type SubmittedQuestion = { question: string; expectedPoint: string }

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
  if (misses || (!result.outcome_counts && result.failed_cases.length)) {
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
        .filter(({ status }) => status !== 'Passed')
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
